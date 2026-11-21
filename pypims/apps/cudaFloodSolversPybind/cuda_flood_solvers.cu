// ======================================================================================
// Name                :    High-Performance Integrated Modelling System
// Description         :    This code pack provides a generic framework for developing 
//                          Geophysical CFD software. Legacy name: GeoClasses
// ======================================================================================
// Version             :    1.0.1 
// Author              :    Xilin Xia
// Create Time         :    2014/10/04
// Update Time         :    2020/04/26
// ======================================================================================
// LICENCE: GPLv3 
// ======================================================================================


/*!
\file urban_flood_simulator.cu
\brief Source file for component test

*/

#ifdef _WIN32
#include <direct.h>
// MSDN recommends against using getcwd & chdir names
#define cwd _getcwd
#define cd _chdir
#else
#include "unistd.h"
#define cwd getcwd
#define cd chdir
#endif

#include <iostream>
#include <chrono>
#include <cmath>
#include <cuda_runtime_api.h>
#include <cuda.h>
//Header file for barrier
#include <thread>
#include <functional>
//These header files are the primitive types
#include "Flag.h"
#include "Scalar.h"
#include "Vector.h"
#include "cuda_arrays.h"
//These header files are for the fields
#include "mapped_field.h"
#include "cuda_mapped_field.h"
//These header files are for finite volume mesh
#include "mesh_fv_reduced.h"
#include "mesh_interface.h"
#include "cuda_mesh_fv.h"
#include "mesh_fv_cartesian.h"
//These header files are for input and output
#include "gisAsciiMesh_reader.h"
#include "gmsh_reader.h"
#include "field_reader.h"
#include "cuda_simple_writer.h"
#include "cuda_backup_writer.h"
#include "cuda_gauges_writer.h"
#include "cuda_gisascii_writer.h"
//These header files are for shallow water equations advection
#include "cuda_advection_NSWEs.h"
//The header file for gradient
#include "cuda_gradient.h"
//The header file for limiter
#include "cuda_limiter.h"
//The header file for friction
#include "cuda_friction.h"
//The header file for infiltration
#include "cuda_infiltration.h"
//The header file for field algebra
#include "cuda_field_algebra.h"
//The header file for integrator
#include "cuda_integrators.h"
//The header file for device query
#include "cuda_device_query.h"
//data bank files

//The header file for time controllinh
#include "cuda_adaptive_time_control.h"
#include "audit_mass_balance.h"
#include "audit_local.h"
#include "forcing_clock.h"
#include "multigpu_runtime.h"
#include "precise_output.h"
// Legacy frozen audit builds retain their original opt-in files.
// 历史冻结审计构建保留其原有的显式输入文件开关。
#ifndef PYPIMS_ENABLE_AUDIT
#define PYPIMS_ENABLE_AUDIT 1
#endif
#if PYPIMS_ENABLE_AUDIT
#include "audit_update.h"
#endif
#include <thrust/device_ptr.h>
#include <thrust/reduce.h>
#include <pybind11/pybind11.h>
namespace py = pybind11;


//using the name space for GeoClasses
using namespace GC;

template<typename T>
void read_binary_file(const std::string& filename, std::vector<T>& buffer) {
    std::ifstream file(filename, std::ios::binary | std::ios::ate);
    if (!file) {
        throw std::runtime_error("Cannot open SGS file: " + filename);
    }
    std::streamsize size = file.tellg();
    if(size<=0 || size%sizeof(T)!=0)
        throw std::runtime_error("Invalid SGS binary byte count: " + filename);
    file.seekg(0, std::ios::beg);
    buffer.resize(size / sizeof(T));
    if (!file.read((char*)buffer.data(), size)) {
        throw std::runtime_error("Cannot read complete SGS file: " + filename);
    }
    for(const auto value:buffer)if(!std::isfinite(value))
        throw std::runtime_error("Non-finite SGS value: " + filename);
}

__global__ void UpdateSGSEtaKernel(Scalar* h, Scalar* z, Scalar* eta, Scalar* cell_volume, SGS_Data sgs_data, int n) {
    int idx = blockDim.x * blockIdx.x + threadIdx.x;
    // Grid-stride loop: the launch dimensions are fixed, not proportional to n.
    // 按网格步长遍历；启动规模固定，不随单元数 n 成比例增长。
    for (; idx < n; idx += blockDim.x * gridDim.x)
        eta[idx] = sgs_eta_from_volume(sgs_data,idx,h[idx]*cell_volume[idx]);
}

// The same worker executes the single-device and partitioned numerical path.
// 单设备与分区求解共用同一个工作函数和数值更新流程。
int run_partition(const std::string& work_dir,sgmulti::Runtime* runtime=nullptr,int rank=0){
  const auto wall_start=std::chrono::steady_clock::now();
  auto path=[&](const char* relative){return work_dir+"/"+relative;};
  const std::string output_dir=path("output/");
  std::ifstream device_setup_file(path("input/device_setup.dat"));
  int device_id=0;
  if(!(device_setup_file>>device_id)||device_id<0)throw std::runtime_error("Invalid or missing device_setup.dat");
  if(runtime && device_id!=runtime->plan.partitions[rank].device)throw std::runtime_error("Device input differs from partition protocol");
  checkCuda(cudaSetDevice(device_id));
  sgmulti::Resources resources;
  std::cout<<"Partition "<<rank<<" uses logical CUDA device "<<device_id<<std::endl;
  double communication_seconds=0,write_seconds=0,diagnostic_seconds=0;
  auto seconds_since=[](std::chrono::steady_clock::time_point begin){
    return std::chrono::duration<double>(std::chrono::steady_clock::now()-begin).count();
  };
  Scalar backup_time = 0.0;   // Backup time, seconds
  Scalar t_out = 0.0;   // Output time, seconds
  Scalar t_small = 1e-10;   // Small time value, seconds  
  
  Scalar t_current = 0.0;   // Current time, seconds
  Scalar t_all = 0.0;   // Total time, seconds
  Scalar dt_out = 0.5;   // Output time interval, seconds
  Scalar backup_interval = 0.0;   // Backup interval, seconds

  //*******************Read times setup value from file
   std::ifstream times_setup_file(path("input/times_setup.dat").c_str());
   if (!times_setup_file) {
     throw std::runtime_error("Missing times_setup.dat");
   }
   else {
     Scalar _time;
     std::vector<Scalar> GPU_Time_Values;
     while (times_setup_file >> _time) {
       GPU_Time_Values.push_back(_time);
     }
     if(GPU_Time_Values.size()!=4)throw std::runtime_error("times_setup.dat requires four values");
     t_current = GPU_Time_Values[0];
     t_all = GPU_Time_Values[1];
     dt_out = GPU_Time_Values[2];
     backup_interval = GPU_Time_Values[3];
     std::cout << "Current time: " << t_current << "s" << std::endl;
     std::cout << "Total time: " << t_all << "s" << std::endl;
     std::cout << "Output time interval: " << dt_out << "s" << std::endl;
     std::cout << "Backup interval: " << backup_interval << "s" << std::endl;
   }
  //********************************
  
  if(!std::isfinite(t_current)||!std::isfinite(t_all)||!std::isfinite(dt_out)||!std::isfinite(backup_interval)||t_current<0||t_all<=t_current||dt_out<=0||backup_interval<=0)
    throw std::runtime_error("Invalid simulation/output/backup times");

  // time stepper
  Scalar courant=0.5, maximum_dt=1e30;
  std::ifstream numerical_options(path("input/numerics.dat").c_str());
  if (numerical_options.good()) {
    if (!(numerical_options>>courant>>maximum_dt) || !std::isfinite(courant) || !std::isfinite(maximum_dt) || courant<=0 || courant>0.5 || maximum_dt<=0)
      throw std::runtime_error("numerics.dat requires 0<CFL<=0.5 and maximum_dt>0");
  }
  cuAdaptiveTimeControl2D time_controller(0.005, t_all, courant, t_current);  // dt, end, Courant, current

  while(t_out < t_current){
    t_out += dt_out;
  }

  while(backup_time < t_current){
    backup_time += backup_interval;
  }

  std::shared_ptr<unstructuredFvMesh>  mesh = std::make_shared<CartesianFvMesh>(path("input/mesh/DEM.txt").c_str());

  std::cout << "Read in mesh successfully" << std::endl;

  //creating mesh on device
  std::shared_ptr<cuUnstructuredFvMesh>  mesh_ptr_dev = std::make_shared<cuUnstructuredFvMesh>(fvMeshQueries(mesh));
  
  //Read in field data
  fvScalarFieldOnCell z_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "z"));  // river bed elevation, m
  fvScalarFieldOnCell h_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "h"));  // water depth, m
  fvVectorFieldOnCell hU_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "hU"));  // [h*Ux, h*Uy]
  fvScalarFieldOnCell manning_coef_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "manning")); // Manning's coefficient

  //precipitation
  fvScalarFieldOnCell precipitation_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "precipitation"));  // precipitation, m/second

  //infiltration
  fvScalarFieldOnCell culmulative_depth_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "cumulative_depth"));
  fvScalarFieldOnCell hydraulic_conductivity_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "hydraulic_conductivity"));
  fvScalarFieldOnCell capillary_head_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "capillary_head"));
  fvScalarFieldOnCell water_content_diff_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "water_content_diff"));

  //sewer sink
  fvScalarFieldOnCell sewer_sink_host(fvMeshQueries(mesh), completeFieldReader(path("input/field/").c_str(), "sewer_sink"));   // m/second


  std::cout << "Read in field successfully" << std::endl;

  // ---------------------------------------------------------
  // SGS Data Loading & Texture Binding
  // ---------------------------------------------------------
  bool use_sgs = false;
  int sgs_num_levels = 0;
  int sgs_ratio = 1;

  // Textures (Volume, Z, Area)
  cudaArray* cuArray_sgs_vol = nullptr;
  cudaTextureObject_t tex_sgs_vol = 0;

  cudaArray* cuArray_sgs_z = nullptr;
  cudaTextureObject_t tex_sgs_z = 0;

  cudaArray* cuArray_sgs_z_from_vol = nullptr;
  cudaTextureObject_t tex_sgs_z_from_vol = 0;

  cudaArray* cuArray_sgs_face_e_area = nullptr;
  cudaTextureObject_t tex_sgs_face_e_area = 0;

  cudaArray* cuArray_sgs_face_n_area = nullptr;
  cudaTextureObject_t tex_sgs_face_n_area = 0;

  cudaArray* cuArray_sgs_face_w_area = nullptr;
  cudaTextureObject_t tex_sgs_face_w_area = 0;

  cudaArray* cuArray_sgs_face_s_area = nullptr;
  cudaTextureObject_t tex_sgs_face_s_area = 0;

  cudaArray* cuArray_sgs_face_e_width = nullptr;
  cudaTextureObject_t tex_sgs_face_e_width = 0;

  cudaArray* cuArray_sgs_face_n_width = nullptr;
  cudaTextureObject_t tex_sgs_face_n_width = 0;

  cudaArray* cuArray_sgs_face_w_width = nullptr;
  cudaTextureObject_t tex_sgs_face_w_width = 0;

  cudaArray* cuArray_sgs_face_s_width = nullptr;
  cudaTextureObject_t tex_sgs_face_s_width = 0;

  // Cell wetted area/perimeter curves (Aw/Pw)
  cudaArray* cuArray_sgs_cell_aw = nullptr;
  cudaTextureObject_t tex_sgs_cell_aw = 0;

  cudaArray* cuArray_sgs_cell_pw = nullptr;
  cudaTextureObject_t tex_sgs_cell_pw = 0;

  // Scalar Maps (Min/Max Z, Max Vol/Area) - Device Pointers
  float* d_sgs_cell_min_z = nullptr;
  float* d_sgs_cell_max_z = nullptr;
  float* d_sgs_cell_max_vol = nullptr;

  float* d_sgs_face_e_min_z = nullptr;
  float* d_sgs_face_e_max_z = nullptr;
  float* d_sgs_face_e_max_area = nullptr;
  float* d_sgs_face_e_max_width = nullptr;

  float* d_sgs_face_n_min_z = nullptr;
  float* d_sgs_face_n_max_z = nullptr;
  float* d_sgs_face_n_max_area = nullptr;
  float* d_sgs_face_n_max_width = nullptr;

  float* d_sgs_face_w_min_z = nullptr;
  float* d_sgs_face_w_max_z = nullptr;
  float* d_sgs_face_w_max_area = nullptr;
  float* d_sgs_face_w_max_width = nullptr;

  float* d_sgs_face_s_min_z = nullptr;
  float* d_sgs_face_s_max_z = nullptr;
  float* d_sgs_face_s_max_area = nullptr;
  float* d_sgs_face_s_max_width = nullptr;

  // scalar maps for Aw/Pw
  float* d_sgs_cell_max_aw = nullptr;
  float* d_sgs_cell_max_pw = nullptr;

  std::string mesh_directory = path("input/mesh/").c_str();
  std::ifstream sgs_check(mesh_directory + "SGS_Cell_Vol.dat");
  if (!sgs_check.good() && std::ifstream(mesh_directory + "sgs_ratio.txt").good()) {
      throw std::runtime_error("SGS marker exists but SGS_Cell_Vol.dat is missing");
  }
  
  if (sgs_check.good()) {
      use_sgs = true;
      std::cout << "SGS files detected. Initializing SGS..." << std::endl;
      
      // 1. Load Data from Binary Files
      std::vector<float> host_vol, host_z, host_z_from_vol;
      std::vector<float> host_face_e_area, host_face_n_area;
      std::vector<float> host_face_w_area, host_face_s_area;

      std::vector<float> host_face_e_width, host_face_n_width;
      std::vector<float> host_face_w_width, host_face_s_width;


      // Aw/Pw tables (required when SGS is enabled)
      std::vector<float> host_cell_aw, host_cell_pw;
      std::vector<float> host_cell_max_aw, host_cell_max_pw;
      
      // Scalar maps
      std::vector<float> host_cell_min_z, host_cell_max_z, host_cell_max_vol;
      std::vector<float> host_face_e_min_z, host_face_e_max_z, host_face_e_max_area;
      std::vector<float> host_face_e_max_width;
      std::vector<float> host_face_n_min_z, host_face_n_max_z, host_face_n_max_area;
      std::vector<float> host_face_n_max_width;
      std::vector<float> host_face_w_min_z, host_face_w_max_z, host_face_w_max_area;
      std::vector<float> host_face_w_max_width;
      std::vector<float> host_face_s_min_z, host_face_s_max_z, host_face_s_max_area;
      std::vector<float> host_face_s_max_width;

      // Read Tables
      read_binary_file(mesh_directory + "SGS_Cell_Vol.dat", host_vol);
      read_binary_file(mesh_directory + "SGS_Cell_Z.dat", host_z);
      read_binary_file(mesh_directory + "SGS_Cell_Z_from_Vol.dat", host_z_from_vol);
      read_binary_file(mesh_directory + "SGS_FaceE_Area.dat", host_face_e_area);
      read_binary_file(mesh_directory + "SGS_FaceN_Area.dat", host_face_n_area);

      read_binary_file(mesh_directory + "SGS_FaceE_Width.dat", host_face_e_width);
      read_binary_file(mesh_directory + "SGS_FaceN_Width.dat", host_face_n_width);

      // Optional but required for 4-face per-cell SGS
      read_binary_file(mesh_directory + "SGS_FaceW_Area.dat", host_face_w_area);
      read_binary_file(mesh_directory + "SGS_FaceS_Area.dat", host_face_s_area);

      read_binary_file(mesh_directory + "SGS_FaceW_Width.dat", host_face_w_width);
      read_binary_file(mesh_directory + "SGS_FaceS_Width.dat", host_face_s_width);
      
      // Read Scalars
      read_binary_file(mesh_directory + "SGS_Cell_MinZ.dat", host_cell_min_z);
      read_binary_file(mesh_directory + "SGS_Cell_MaxZ.dat", host_cell_max_z);
      read_binary_file(mesh_directory + "SGS_Cell_MaxVol.dat", host_cell_max_vol);
      
      read_binary_file(mesh_directory + "SGS_FaceE_MinZ.dat", host_face_e_min_z);
      read_binary_file(mesh_directory + "SGS_FaceE_MaxZ.dat", host_face_e_max_z);
      read_binary_file(mesh_directory + "SGS_FaceE_MaxArea.dat", host_face_e_max_area);
      read_binary_file(mesh_directory + "SGS_FaceE_MaxWidth.dat", host_face_e_max_width);
      
      read_binary_file(mesh_directory + "SGS_FaceN_MinZ.dat", host_face_n_min_z);
      read_binary_file(mesh_directory + "SGS_FaceN_MaxZ.dat", host_face_n_max_z);
      read_binary_file(mesh_directory + "SGS_FaceN_MaxArea.dat", host_face_n_max_area);
      read_binary_file(mesh_directory + "SGS_FaceN_MaxWidth.dat", host_face_n_max_width);

      read_binary_file(mesh_directory + "SGS_FaceW_MinZ.dat", host_face_w_min_z);
      read_binary_file(mesh_directory + "SGS_FaceW_MaxZ.dat", host_face_w_max_z);
      read_binary_file(mesh_directory + "SGS_FaceW_MaxArea.dat", host_face_w_max_area);
      read_binary_file(mesh_directory + "SGS_FaceW_MaxWidth.dat", host_face_w_max_width);

      read_binary_file(mesh_directory + "SGS_FaceS_MinZ.dat", host_face_s_min_z);
      read_binary_file(mesh_directory + "SGS_FaceS_MaxZ.dat", host_face_s_max_z);
      read_binary_file(mesh_directory + "SGS_FaceS_MaxArea.dat", host_face_s_max_area);
      read_binary_file(mesh_directory + "SGS_FaceS_MaxWidth.dat", host_face_s_max_width);

      // Aw/Pw (required)
      read_binary_file(mesh_directory + "SGS_Cell_Aw.dat", host_cell_aw);
      read_binary_file(mesh_directory + "SGS_Cell_Pw.dat", host_cell_pw);
      read_binary_file(mesh_directory + "SGS_Cell_MaxAw.dat", host_cell_max_aw);
      read_binary_file(mesh_directory + "SGS_Cell_MaxPw.dat", host_cell_max_pw);
      
      int num_cells = static_cast<int>(mesh->cell_size());
      int num_levels = (num_cells > 0) ? static_cast<int>(host_vol.size() / num_cells) : 0;
      sgs_num_levels = num_levels;

      const bool vol_ok = (num_cells > 0) && (static_cast<int>(host_vol.size()) == num_cells * num_levels) && (num_levels > 0);
      const bool z_ok = (static_cast<int>(host_z.size()) == num_cells * num_levels);
      const bool zinv_ok = (static_cast<int>(host_z_from_vol.size()) == num_cells * num_levels);

      int num_faces_e = (num_levels > 0) ? static_cast<int>(host_face_e_area.size() / num_levels) : 0;
      int num_faces_n = (num_levels > 0) ? static_cast<int>(host_face_n_area.size() / num_levels) : 0;
      int num_faces_w = (num_levels > 0) ? static_cast<int>(host_face_w_area.size() / num_levels) : 0;
      int num_faces_s = (num_levels > 0) ? static_cast<int>(host_face_s_area.size() / num_levels) : 0;

        const bool face_table_ok =
          (static_cast<int>(host_face_e_area.size()) == num_faces_e * num_levels) &&
          (static_cast<int>(host_face_n_area.size()) == num_faces_n * num_levels) &&
          (static_cast<int>(host_face_w_area.size()) == num_faces_w * num_levels) &&
          (static_cast<int>(host_face_s_area.size()) == num_faces_s * num_levels) &&
          (static_cast<int>(host_face_e_width.size()) == num_faces_e * num_levels) &&
          (static_cast<int>(host_face_n_width.size()) == num_faces_n * num_levels) &&
          (static_cast<int>(host_face_w_width.size()) == num_faces_w * num_levels) &&
          (static_cast<int>(host_face_s_width.size()) == num_faces_s * num_levels);

      const bool cell_scalar_ok =
          static_cast<int>(host_cell_min_z.size()) == num_cells &&
          static_cast<int>(host_cell_max_z.size()) == num_cells &&
          static_cast<int>(host_cell_max_vol.size()) == num_cells;

      const bool face_scalar_ok =
          static_cast<int>(host_face_e_min_z.size()) == num_cells &&
          static_cast<int>(host_face_e_max_z.size()) == num_cells &&
          static_cast<int>(host_face_e_max_area.size()) == num_cells &&
          static_cast<int>(host_face_e_max_width.size()) == num_cells &&
          static_cast<int>(host_face_n_min_z.size()) == num_cells &&
          static_cast<int>(host_face_n_max_z.size()) == num_cells &&
          static_cast<int>(host_face_n_max_area.size()) == num_cells &&
          static_cast<int>(host_face_n_max_width.size()) == num_cells &&
          static_cast<int>(host_face_w_min_z.size()) == num_cells &&
          static_cast<int>(host_face_w_max_z.size()) == num_cells &&
          static_cast<int>(host_face_w_max_area.size()) == num_cells &&
          static_cast<int>(host_face_w_max_width.size()) == num_cells &&
          static_cast<int>(host_face_s_min_z.size()) == num_cells &&
          static_cast<int>(host_face_s_max_z.size()) == num_cells &&
          static_cast<int>(host_face_s_max_area.size()) == num_cells &&
          static_cast<int>(host_face_s_max_width.size()) == num_cells;

            const bool awpw_ok =
              (static_cast<int>(host_cell_aw.size()) == num_cells * num_levels &&
               static_cast<int>(host_cell_pw.size()) == num_cells * num_levels &&
               static_cast<int>(host_cell_max_aw.size()) == num_cells &&
               static_cast<int>(host_cell_max_pw.size()) == num_cells);

      if (!vol_ok || !z_ok || !zinv_ok || !cell_scalar_ok || !face_table_ok || !face_scalar_ok || !awpw_ok ||
          num_faces_e != num_cells || num_faces_n != num_cells || num_faces_w != num_cells || num_faces_s != num_cells) {
        std::cerr << "SGS table size mismatch. Disabling SGS. "
                  << "cells=" << num_cells << ", levels=" << num_levels
                  << ", faceE=" << num_faces_e << ", faceN=" << num_faces_n
                  << ", faceW=" << num_faces_w << ", faceS=" << num_faces_s
                  << ", vol_vals=" << host_vol.size() << ", z_vals=" << host_z.size()
                  << ", zinv_vals=" << host_z_from_vol.size() << std::endl;
        throw std::runtime_error("SGS table size mismatch; refusing to change model silently");
      }

      std::ifstream ratio_file(mesh_directory + "sgs_ratio.txt");
      if (ratio_file.good()) {
          ratio_file >> sgs_ratio;
      }

        if (!use_sgs) {
          sgs_num_levels = 0;
          std::cerr << "SGS initialization aborted (disabled after checks)." << std::endl;
        } else {
          std::cout << "SGS Table Size: " << num_cells << " cells x " << num_levels << " levels" << std::endl;
        }

        // 2. Create Textures
        // Helper lambda for texture creation
        auto create_texture = [&](std::vector<float>& data, cudaArray*& cuArray, cudaTextureObject_t& texObj, int width, int height) {
          cudaChannelFormatDesc channelDesc = cudaCreateChannelDesc(32, 0, 0, 0, cudaChannelFormatKindFloat);
          checkCuda(cudaMallocArray(&cuArray, &channelDesc, width, height));
          resources.arrays.push_back(cuArray);
          checkCuda(cudaMemcpy2DToArray(cuArray, 0, 0, data.data(), 
                                        width * sizeof(float), width * sizeof(float), height, 
                                        cudaMemcpyHostToDevice));
          
          struct cudaResourceDesc resDesc;
          memset(&resDesc, 0, sizeof(resDesc));
          resDesc.resType = cudaResourceTypeArray;
          resDesc.res.array.array = cuArray;

          struct cudaTextureDesc texDesc;
          memset(&texDesc, 0, sizeof(texDesc));
          texDesc.addressMode[0] = cudaAddressModeClamp;
          texDesc.addressMode[1] = cudaAddressModeClamp;
          texDesc.filterMode = cudaFilterModeLinear;
          texDesc.readMode = cudaReadModeElementType;
          texDesc.normalizedCoords = 0; // Use unnormalized coordinates (0..width)

          checkCuda(cudaCreateTextureObject(&texObj, &resDesc, &texDesc, NULL));
          resources.textures.push_back(texObj);
      };

          if (use_sgs) {
            create_texture(host_vol, cuArray_sgs_vol, tex_sgs_vol, num_levels, num_cells);
            create_texture(host_z, cuArray_sgs_z, tex_sgs_z, num_levels, num_cells);
            create_texture(host_z_from_vol, cuArray_sgs_z_from_vol, tex_sgs_z_from_vol, num_levels, num_cells);
          
            // Face E/N (stored per packed cell id)
            create_texture(host_face_e_area, cuArray_sgs_face_e_area, tex_sgs_face_e_area, num_levels, num_faces_e);
            create_texture(host_face_n_area, cuArray_sgs_face_n_area, tex_sgs_face_n_area, num_levels, num_faces_n);

            create_texture(host_face_e_width, cuArray_sgs_face_e_width, tex_sgs_face_e_width, num_levels, num_faces_e);
            create_texture(host_face_n_width, cuArray_sgs_face_n_width, tex_sgs_face_n_width, num_levels, num_faces_n);

            // Face W/S (stored per packed cell id)
            create_texture(host_face_w_area, cuArray_sgs_face_w_area, tex_sgs_face_w_area, num_levels, num_faces_w);
            create_texture(host_face_s_area, cuArray_sgs_face_s_area, tex_sgs_face_s_area, num_levels, num_faces_s);

            create_texture(host_face_w_width, cuArray_sgs_face_w_width, tex_sgs_face_w_width, num_levels, num_faces_w);
            create_texture(host_face_s_width, cuArray_sgs_face_s_width, tex_sgs_face_s_width, num_levels, num_faces_s);

            // Aw/Pw (stored per packed cell id)
            create_texture(host_cell_aw, cuArray_sgs_cell_aw, tex_sgs_cell_aw, num_levels, num_cells);
            create_texture(host_cell_pw, cuArray_sgs_cell_pw, tex_sgs_cell_pw, num_levels, num_cells);
          
            // 3. Copy Scalar Maps to Device
            auto copy_to_device = [&](std::vector<float>& host_data, float*& device_ptr) {
              checkCuda(cudaMalloc(&device_ptr, host_data.size() * sizeof(float)));
              resources.pointers.push_back(device_ptr);
              checkCuda(cudaMemcpy(device_ptr, host_data.data(), host_data.size() * sizeof(float), cudaMemcpyHostToDevice));
            };
          
            copy_to_device(host_cell_min_z, d_sgs_cell_min_z);
            copy_to_device(host_cell_max_z, d_sgs_cell_max_z);
            copy_to_device(host_cell_max_vol, d_sgs_cell_max_vol);
          
            copy_to_device(host_face_e_min_z, d_sgs_face_e_min_z);
            copy_to_device(host_face_e_max_z, d_sgs_face_e_max_z);
            copy_to_device(host_face_e_max_area, d_sgs_face_e_max_area);
            copy_to_device(host_face_e_max_width, d_sgs_face_e_max_width);
          
            copy_to_device(host_face_n_min_z, d_sgs_face_n_min_z);
            copy_to_device(host_face_n_max_z, d_sgs_face_n_max_z);
            copy_to_device(host_face_n_max_area, d_sgs_face_n_max_area);
            copy_to_device(host_face_n_max_width, d_sgs_face_n_max_width);

            copy_to_device(host_face_w_min_z, d_sgs_face_w_min_z);
            copy_to_device(host_face_w_max_z, d_sgs_face_w_max_z);
            copy_to_device(host_face_w_max_area, d_sgs_face_w_max_area);
            copy_to_device(host_face_w_max_width, d_sgs_face_w_max_width);

            copy_to_device(host_face_s_min_z, d_sgs_face_s_min_z);
            copy_to_device(host_face_s_max_z, d_sgs_face_s_max_z);
            copy_to_device(host_face_s_max_area, d_sgs_face_s_max_area);
            copy_to_device(host_face_s_max_width, d_sgs_face_s_max_width);

            copy_to_device(host_cell_max_aw, d_sgs_cell_max_aw);
            copy_to_device(host_cell_max_pw, d_sgs_cell_max_pw);
          
            std::cout << "SGS Textures and Scalar Maps initialized." << std::endl;
          }
  }

  SGS_Data sgs_data = {};
  sgs_data.use_sgs = use_sgs;
  sgs_data.num_levels = sgs_num_levels;
  sgs_data.sgs_ratio = sgs_ratio;
  sgs_data.tex_vol = tex_sgs_vol;
  sgs_data.tex_z = tex_sgs_z;
  sgs_data.tex_z_from_vol = tex_sgs_z_from_vol;
  sgs_data.tex_face_e_area = tex_sgs_face_e_area;
  sgs_data.tex_face_n_area = tex_sgs_face_n_area;
  sgs_data.tex_face_w_area = tex_sgs_face_w_area;
  sgs_data.tex_face_s_area = tex_sgs_face_s_area;
  sgs_data.tex_face_e_width = tex_sgs_face_e_width;
  sgs_data.tex_face_n_width = tex_sgs_face_n_width;
  sgs_data.tex_face_w_width = tex_sgs_face_w_width;
  sgs_data.tex_face_s_width = tex_sgs_face_s_width;
  sgs_data.d_cell_min_z = d_sgs_cell_min_z;
  sgs_data.d_cell_max_z = d_sgs_cell_max_z;
  sgs_data.d_cell_max_vol = d_sgs_cell_max_vol;
  sgs_data.d_face_e_min_z = d_sgs_face_e_min_z;
  sgs_data.d_face_e_max_z = d_sgs_face_e_max_z;
  sgs_data.d_face_e_max_area = d_sgs_face_e_max_area;
  sgs_data.d_face_e_max_width = d_sgs_face_e_max_width;
  sgs_data.d_face_n_min_z = d_sgs_face_n_min_z;
  sgs_data.d_face_n_max_z = d_sgs_face_n_max_z;
  sgs_data.d_face_n_max_area = d_sgs_face_n_max_area;
  sgs_data.d_face_n_max_width = d_sgs_face_n_max_width;
  sgs_data.d_face_w_min_z = d_sgs_face_w_min_z;
  sgs_data.d_face_w_max_z = d_sgs_face_w_max_z;
  sgs_data.d_face_w_max_area = d_sgs_face_w_max_area;
  sgs_data.d_face_w_max_width = d_sgs_face_w_max_width;
  sgs_data.d_face_s_min_z = d_sgs_face_s_min_z;
  sgs_data.d_face_s_max_z = d_sgs_face_s_max_z;
  sgs_data.d_face_s_max_area = d_sgs_face_s_max_area;
  sgs_data.d_face_s_max_width = d_sgs_face_s_max_width;

  sgs_data.tex_cell_aw = tex_sgs_cell_aw;
  sgs_data.tex_cell_pw = tex_sgs_cell_pw;
  sgs_data.d_cell_max_aw = d_sgs_cell_max_aw;
  sgs_data.d_cell_max_pw = d_sgs_cell_max_pw;

  //h, z, hU on device
  cuFvMappedField<Scalar, on_cell> z_old(z_host, mesh_ptr_dev);
  cuFvMappedField<Scalar, on_cell> z(z_host,mesh_ptr_dev);  // river bed elevation
  cuFvMappedField<Scalar, on_cell> h(h_host,mesh_ptr_dev);  // water depth
  cuFvMappedField<Vector, on_cell> hU(hU_host, mesh_ptr_dev);  // [h*Ux, h*Uy]
#if PYPIMS_ENABLE_AUDIT
  readAuditState(h,hU,work_dir);
#else
  // Prediction builds reject counterfactual inputs instead of silently ignoring them.
  // 预测构建明确拒绝反事实输入，避免静默忽略导致误用。
  for (const char* relative : {"input/audit_state.bin", "input/audit_one_step.enabled", "input/audit_inflow_cumulative.dat"})
    if (std::ifstream(path(relative)).good())
      throw std::runtime_error(std::string("Audit-only input requires PYPIMS_ENABLE_AUDIT=ON: ") + relative);
#endif
  cuFvMappedField<Scalar, on_cell> manning_coef(manning_coef_host, mesh_ptr_dev);
  cuFvMappedField<Scalar, on_cell> culmulative_depth(culmulative_depth_host, mesh_ptr_dev);
  cuFvMappedField<Scalar, on_cell> hydraulic_conductivity(hydraulic_conductivity_host, mesh_ptr_dev);
  cuFvMappedField<Scalar, on_cell> capillary_head(capillary_head_host, mesh_ptr_dev);
  cuFvMappedField<Scalar, on_cell> water_content_diff(water_content_diff_host, mesh_ptr_dev);
  cuFvMappedField<Scalar, on_cell> sewer_sink(sewer_sink_host, mesh_ptr_dev);
  fv::cuUnaryOn(sewer_sink, [] __device__(Scalar& a) -> Scalar{ return -1.0*a; });

  cuArray<int> owned_cells(runtime?h.data.size():0);
  if(runtime){
    const auto& p=runtime->plan.partitions[rank];
    if(p.global.size()!=h.data.size())throw std::runtime_error("Partition cell count mismatch");
    for(size_t j=0;j<p.global.size();++j)owned_cells.host_ptr()[j]=(p.owner[j]==rank);
    owned_cells.sync_by_host();sgs_data.owned_cells=owned_cells.dev_ptr();
  }

  //maximum innundated depth
  // Include the initial state in the running maximum, including draining cases.
  // 逐步最大值包含初始状态，避免持续排水时漏记初始峰值。
  cuFvMappedField<Scalar, on_cell> h_max(h, full);

  //x and y components of hU
  cuFvMappedField<Scalar, on_cell> hUx(h, partial);
  cuFvMappedField<Scalar, on_cell> hUy(h, partial);

  //surface elevation eta
  cuFvMappedField<Scalar, on_cell> eta(h, partial);

  //creating gauges writer
  cuGaugesWriter<Scalar, on_cell> h_writer(fvMeshQueries(mesh), h, path("input/field/gauges_pos.dat").c_str(), path("output/h_gauges.dat").c_str());
  cuGaugesWriter<Scalar, on_cell> eta_writer(fvMeshQueries(mesh), eta, path("input/field/gauges_pos.dat").c_str(), path("output/eta_gauges.dat").c_str());
  cuGaugesWriter<Vector, on_cell> hU_writer(fvMeshQueries(mesh), hU, path("input/field/gauges_pos.dat").c_str(), path("output/hU_gauges.dat").c_str());

  //precipitation
  cuFvMappedField<Scalar, on_cell> precipitation(precipitation_host, mesh_ptr_dev);

  //advections
  cuFvMappedField<Scalar, on_cell> h_advection(h, partial);
  cuFvMappedField<Vector, on_cell> hU_advection(hU, partial);

  //gradient
  cuFvMappedField<Vector, on_cell> z_gradient(hU, partial);
  fv::cuLimitedGradientCartesian(z, z_gradient);  // calculate elevation gradient based on DEM z

  //gravity
  cuFvMappedField<Scalar, on_cell> gravity(h, partial);
  //setting gravity to single value 9.81
  fv::cuUnaryOn(gravity, [] __device__ (Scalar& a) -> Scalar{return 9.81;}); 

  //update boundary to current time
  z.update_time(time_controller.current(), 0.0);
  z.update_boundary_values();
  h.update_time(time_controller.current(), 0.0);
  h.update_boundary_values();
  hU.update_time(time_controller.current(), 0.0);
  hU.update_boundary_values();

  //ascii raster writer
  cuGisAsciiWriter raster_writer(path("input/mesh/DEM.txt").c_str());

  auto initial_write_start=std::chrono::steady_clock::now();
  PreciseOutput precise(work_dir,h,eta,hU,h_max,runtime!=nullptr);
  //write the initial profile
  fv::cuUnary(hU, hUx, [] __device__(Vector& a) -> Scalar{ return a.x; });
  fv::cuUnary(hU, hUy, [] __device__(Vector& a) -> Scalar{ return a.y; });
  raster_writer.write(h, "h", t_out,output_dir.c_str());
  raster_writer.write(hUx, "hUx", t_out,output_dir.c_str());
  raster_writer.write(hUy, "hUy", t_out,output_dir.c_str());
  t_out += dt_out;
  
  if(sgs_data.use_sgs)UpdateSGSEtaKernel<<<BLOCKS_PER_GRID,THREADS_PER_BLOCK>>>(h.data.dev_ptr(),z.data.dev_ptr(),eta.data.dev_ptr(),h.mesh->cell_volumes.dev_ptr(),sgs_data,h.data.size());
  else fv::cuBinary(h,z,eta,[] __device__(Scalar& a,Scalar& b)->Scalar{return a+b;});
  precise.write(time_controller.current());

  //write initial depth
  raster_writer.write(h, "h", time_controller.current(),output_dir.c_str());
  write_seconds+=seconds_since(initial_write_start);

  int cnt = 0;  // counter for output timesteps

  //print current time
  std::cout << time_controller.current() << std::endl;

  std::ofstream fout;
  fout.open(path("output/timestep_log.txt").c_str());
  fout << std::setprecision(17);

  double total_runtime = 0.0;
  cudaEvent_t start, stop;  // Record GPU running time
  checkCuda(cudaEventCreate(&start));resources.events.push_back(start);
  checkCuda(cudaEventCreate(&stop));resources.events.push_back(stop);

  h.update_boundary_source(path("input/field/").c_str(), "h");  // Read boundary values for h
  hU.update_boundary_source(path("input/field/").c_str(), "hU");  // Read boundary values for hU

  cuArray<Scalar> draining_factor(sgs_data.use_sgs?h.data.size():0);
  cuArray<Vector> balanced_face_momentum((sgs_data.use_sgs||runtime)?4*h.data.size():0);
  cuArray<Scalar> face_volume_flux((sgs_data.use_sgs||runtime)?4*h.data.size():0);
  cuArray<Vector> riemann_face_momentum((sgs_data.use_sgs||runtime)?4*h.data.size():0),bed_face_momentum((sgs_data.use_sgs||runtime)?4*h.data.size():0);
  cuArray<Scalar> face_wet_width((sgs_data.use_sgs||runtime)?4*h.data.size():0);
  if(sgs_data.use_sgs||runtime) {
    sgs_data.draining_factor=draining_factor.dev_ptr();
    sgs_data.balanced_face_momentum=balanced_face_momentum.dev_ptr();
    sgs_data.audit_face_flux=face_volume_flux.dev_ptr();
  }
  if(sgs_data.use_sgs||runtime){
    sgs_data.riemann_face_momentum=riemann_face_momentum.dev_ptr();
    sgs_data.bed_face_momentum=bed_face_momentum.dev_ptr();
    sgs_data.face_wet_width=face_wet_width.dev_ptr();
  }
  if(runtime)runtime->initialize(rank,h.data.size());
  auto exchange=[&](int mode){if(runtime){
    // Charge prior queued kernels to computation, then time transfers and waits.
    // 先将已排队内核的完成时间计入计算，再计时传输及线程等待。
    checkCuda(cudaDeviceSynchronize());
    auto begin=std::chrono::steady_clock::now();
    runtime->exchange(rank,mode,h.data.dev_ptr(),hU.data.dev_ptr(),sgs_data);
    communication_seconds+=std::chrono::duration<double>(std::chrono::steady_clock::now()-begin).count();
  }};
  exchange(0);
  SGSMassAudit mass_audit(h,hU,sgs_data,work_dir);
  SGSLocalAudit local_audit(h,sgs_data,work_dir);
#if PYPIMS_ENABLE_AUDIT
  CumulativeInflowReplay inflow_replay(h,hU,work_dir);
  SGSUpdateAudit update_audit(work_dir,sgs_data.use_sgs&&!runtime);
  const bool audit_one_step=std::ifstream(path("input/audit_one_step.enabled").c_str()).good();
#else
  const bool audit_one_step=false;
#endif
  if(audit_one_step)time_controller.updateByCFL(gravity,h,hU,sgs_data);
  ForcingClock forcing_clock;
  forcing_clock.add(h.time_series);forcing_clock.add(hU.time_series);
  forcing_clock.add(precipitation.data_time_series);

  const double loading_seconds=seconds_since(wall_start)-write_seconds-communication_seconds;
  size_t free_memory=0,total_memory=0;checkCuda(cudaMemGetInfo(&free_memory,&total_memory));
  //Main loop
  do{

    time_controller.set_dt(std::min(time_controller.dt(), t_all-time_controller.current()));
    time_controller.set_dt(forcing_clock.limit(time_controller.current(),std::min(time_controller.dt(),maximum_dt)));
    if (t_out > time_controller.current() + t_small)
        time_controller.set_dt(std::min(time_controller.dt(), t_out-time_controller.current()));
    if(runtime){
      auto reduction_start=std::chrono::steady_clock::now();
      time_controller.set_dt(runtime->minimum(rank,time_controller.dt()));
      communication_seconds+=seconds_since(reduction_start);
    }
    if (!(time_controller.dt() > 0.0) || !std::isfinite(time_controller.dt()))
        throw std::runtime_error("Invalid/non-advancing time step");
    auto audit_start=std::chrono::steady_clock::now();
    mass_audit.begin(h, culmulative_depth);
    local_audit.begin(h,hU);
    diagnostic_seconds+=seconds_since(audit_start);
    checkCuda(cudaEventRecord(start));  // Start recording GPU time

    //calculate the water surface elevation, eta = h + z
    if(!sgs_data.use_sgs)
    {
      fv::cuBinary(h, z, eta, [] __device__ (Scalar& a, Scalar& b) -> Scalar{return a + b;});
    }
    else
    {
      UpdateSGSEtaKernel<<<BLOCKS_PER_GRID, THREADS_PER_BLOCK>>>(h.data.dev_ptr(), z.data.dev_ptr(), eta.data.dev_ptr(), h.mesh->cell_volumes.dev_ptr(), sgs_data, h.data.size());
    }
    
    //calculate advection
    sgs_data.step_dt=time_controller.dt();
    h.update_time(time_controller.current(),audit_one_step?0.0:0.5*time_controller.dt());h.update_boundary_values();
    hU.update_time(time_controller.current(),audit_one_step?0.0:0.5*time_controller.dt());hU.update_boundary_values();
#if PYPIMS_ENABLE_AUDIT
    inflow_replay.apply(time_controller.current(),time_controller.dt(),hU);
#endif
    fv::cuAdvectionSWEsCartesianRaw(gravity,h,z,hU,h_advection,hU_advection,sgs_data);
    exchange(2);
    fv::cuSGSDrainingFactors(h,sgs_data);
    if(sgs_data.use_sgs)exchange(1);
#if PYPIMS_ENABLE_AUDIT
    update_audit.begin(time_controller.current(),time_controller.dt(),h,hU,sgs_data);
#endif
    fv::cuSGSApplyDraining(h,h_advection,hU_advection,sgs_data);
#if PYPIMS_ENABLE_AUDIT
    update_audit.finish(h_advection,hU_advection,sgs_data);
    inflow_replay.observe(time_controller.current(),time_controller.dt(),sgs_data);
#endif

    //multiply advection with -1
    fv::cuUnaryOn(h_advection, [] __device__ (Scalar& a) -> Scalar{return -1.0*a;});
    fv::cuUnaryOn(hU_advection, [] __device__ (Vector& a) -> Vector{return -1.0*a;});
 
    //integration
    fv::cuFrictionManningImplicit(time_controller.dt(), gravity, manning_coef, h, hU, hU_advection, sgs_data);  // update hU
    audit_start=std::chrono::steady_clock::now();
    local_audit.finish(time_controller.current(),time_controller.dt());
    diagnostic_seconds+=seconds_since(audit_start);
    if(audit_one_step)break;
    hU.update_time(time_controller.current(), time_controller.dt());
    hU.update_boundary_values();
    fv::cuEulerIntegrator(h, h_advection, time_controller.dt(), time_controller.current());  // update h 

    audit_start=std::chrono::steady_clock::now();
    mass_audit.after_advection(h);
    diagnostic_seconds+=seconds_since(audit_start);

    //precipitation
    precipitation.update_time(time_controller.current(), 0.5*time_controller.dt());
    precipitation.update_data_values();

    //infiltration, precipitation, sewer sink
    fv::cuTotalSourceSink(h, hU, hydraulic_conductivity, capillary_head, water_content_diff, culmulative_depth, precipitation, sewer_sink, time_controller.dt());  // update h and hU
    h.update_time(time_controller.current(), time_controller.dt());
    h.update_boundary_values();

    audit_start=std::chrono::steady_clock::now();
    mass_audit.finish(time_controller.current(), time_controller.dt(), h, precipitation, sewer_sink, culmulative_depth);
    diagnostic_seconds+=seconds_since(audit_start);

    exchange(0);

    //update maximum depth
    fv::cuBinary(h_max, h, h_max, [] __device__(Scalar& a, Scalar b) -> Scalar{ return fmax(a, b); });

    //forwarding the time
    time_controller.forward();
    time_controller.updateByCFL(gravity, h, hU, sgs_data);

    if (cnt % 100 == 0){
      auto gauge_write_start=std::chrono::steady_clock::now();
      if (!sgs_data.use_sgs)
        fv::cuBinary(h, z, eta, [] __device__ (Scalar& a, Scalar& b) -> Scalar{return a + b;});
      else
        UpdateSGSEtaKernel<<<BLOCKS_PER_GRID, THREADS_PER_BLOCK>>>(h.data.dev_ptr(), z.data.dev_ptr(), eta.data.dev_ptr(), h.mesh->cell_volumes.dev_ptr(), sgs_data, h.data.size());
      h_writer.write(time_controller.current());  // output current water depth simulation at the gauging station
      eta_writer.write(time_controller.current());  // output current water surface elevation simulation at the gauging station
      hU_writer.write(time_controller.current());  // output current momentum simulation at the gauging station
      write_seconds+=seconds_since(gauge_write_start);
    }

    //print current time
    //printf("%f\n", time_controller.current());
    if(rank==0 && cnt%10000==0)std::cout<<time_controller.current()<<std::endl;
    // Record the executed step, not the next local CFL candidate.
    // 记录已执行时间步，不把下一步的局部 CFL 候选值当作实际步长。
    auto log_write_start=std::chrono::steady_clock::now();
    fout << time_controller.current() << " " << sgs_data.step_dt << '\n';
    write_seconds+=seconds_since(log_write_start);
    cnt++;


    // fv::cuBinaryOn(hU, h, momentum_filter);


    checkCuda(cudaEventRecord(stop));  // Stop recording GPU time
    checkCuda(cudaEventSynchronize(stop));

    float elapsed_time = 0.0;
    checkCuda(cudaEventElapsedTime(&elapsed_time, start, stop));
    total_runtime += elapsed_time;

    auto write_start=std::chrono::steady_clock::now();
    // output current simulation results
    if (time_controller.current() >= t_out - t_small){
      std::cout << "Writing output files" << std::endl;
      
      // Update eta for output
      if(!sgs_data.use_sgs)
      {
        fv::cuBinary(h, z, eta, [] __device__ (Scalar& a, Scalar& b) -> Scalar{return a + b;});
      }
      else
      {
        UpdateSGSEtaKernel<<<BLOCKS_PER_GRID, THREADS_PER_BLOCK>>>(h.data.dev_ptr(), z.data.dev_ptr(), eta.data.dev_ptr(), h.mesh->cell_volumes.dev_ptr(), sgs_data, h.data.size());
      }

      fv::cuUnary(hU, hUx, [] __device__(Vector& a) -> Scalar{ return a.x; });
      fv::cuUnary(hU, hUy, [] __device__(Vector& a) -> Scalar{ return a.y; });
      raster_writer.write(h, "h", t_out,output_dir.c_str());
      raster_writer.write(eta, "eta", t_out,output_dir.c_str());
      raster_writer.write(hUx, "hUx", t_out,output_dir.c_str());
      raster_writer.write(hUy, "hUy", t_out,output_dir.c_str());
      precise.write(time_controller.current());
      t_out += dt_out;
    }
    
    // backup current simulation results
    if (time_controller.current() >= backup_time - t_small){
      std::cout << "Writing backup files" << std::endl;
      cuBackupWriter(h, "h_backup_", time_controller.current(),output_dir.c_str());
      cuBackupWriter(hU, "hU_backup_", time_controller.current(),output_dir.c_str());
      while(backup_time<=time_controller.current()+t_small)backup_time+=backup_interval;
    }


    write_seconds+=std::chrono::duration<double>(std::chrono::steady_clock::now()-write_start).count();
  } while (!time_controller.is_end());

  auto final_write_start=std::chrono::steady_clock::now();
  printf("Writing maximum inundated depth.\n");
  raster_writer.write(h_max, "h_max", t_all,output_dir.c_str());
  std::cout<<"Partition "<<rank<<" successfully finished"<<std::endl;
  std::cout << "Total runtime " << total_runtime << "ms" << std::endl;

  std::ofstream runtime_file(path("output/runtime.txt").c_str());
  if (runtime_file.is_open()) {
    runtime_file << "Total runtime: " << total_runtime << " ms" << std::endl;
    runtime_file.close();
  }

  precise.write_maximum(t_all);
  fout.flush();
  write_seconds+=seconds_since(final_write_start);
  double wall_seconds=std::chrono::duration<double>(std::chrono::steady_clock::now()-wall_start).count();
  // Disjoint host-wall stages; diagnostic/device waits are explicitly included.
  // 各项为互不重叠的主机墙钟阶段；诊断包含其设备等待，不宣称纯内核耗时。
  double compute_seconds=wall_seconds-loading_seconds-communication_seconds-write_seconds-diagnostic_seconds;
  std::ofstream performance(path("output/performance.json"));performance<<std::setprecision(17);
  performance<<"{\"rank\":"<<rank<<",\"device\":"<<device_id
    <<",\"loading_seconds\":"<<loading_seconds<<",\"communication_seconds\":"<<communication_seconds
    <<",\"write_seconds\":"<<write_seconds<<",\"diagnostic_seconds_including_device_waits\":"<<diagnostic_seconds
    <<",\"compute_and_control_seconds\":"<<compute_seconds<<",\"total_seconds\":"<<wall_seconds
    <<",\"gpu_event_seconds_including_communication\":"<<total_runtime/1000.
    <<",\"allocated_device_memory_bytes\":"<<total_memory-free_memory<<",\"steps\":"<<cnt<<"}\n";
  if(runtime)runtime->wait();
  return 0;

}

// Python resolves paths and verifies frozen manifests before starting workers.
// Python 在启动工作线程前解析路径并核验冻结的输入清单。
int run(const char* work_dir){
  std::string root=py::str(py::module_::import("pathlib").attr("Path")(work_dir).attr("resolve")());
  py::gil_scoped_release release;
  return run_partition(root);
}
int run_mgpus(const char* work_dir){
  auto partition=py::module_::import("pypims.IO.partition");
  std::string root=py::str(py::module_::import("pathlib").attr("Path")(work_dir).attr("resolve")());
  partition.attr("validate_case")(root);
  {
    py::gil_scoped_release release;
    sgmulti::Runtime runtime(root+"/input/partition.dat");
    std::vector<std::thread> workers;
    try{
      for(size_t rank=0;rank<runtime.plan.partitions.size();++rank)
        workers.emplace_back([&,rank]{try{run_partition(root+"/"+std::to_string(rank),&runtime,rank);}
          catch(...){runtime.abort(std::current_exception());}});
    }catch(...){runtime.abort(std::current_exception());}
    for(auto& worker:workers)if(worker.joinable())worker.join();
    runtime.rethrow();runtime.report(root);
  }
  partition.attr("merge_outputs")(root);
  return 0;
}
