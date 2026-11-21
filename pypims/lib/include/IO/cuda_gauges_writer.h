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
\file cuda_gauges_writer.h
\brief Header file for cuda simple field writer class

*/

#ifndef CUDA_GAUGES_WRITER_H
#define CUDA_GAUGES_WRITER_H

#include <vector>
#include <fstream>
#include <sstream>
#include <memory>
#include <cmath>
#include <stdexcept>
#include <iomanip>
#include <cuda_runtime_api.h>
#include <cuda.h>
#include "Flag.h"
#include "Scalar.h"
#include "Vector.h"
#include "mesh_interface.h"
#include "mapped_field.h"
#include "cuda_mapped_field.h"
#include "cuda_kernel_launch_parameters.h"

namespace GC{
  
  template <typename T, MAPPING_MODES C>
  class cuGaugesWriter{
    
  public:
    
    cuGaugesWriter() = default;
    cuGaugesWriter(const fvMeshQueries& _mesh, const cuFvMappedField<T, C>& phi, const char* gauge_pos_filename, const char* output_filename) :mesh(_mesh){
      std::ifstream input;
      input.open(gauge_pos_filename);
      if (!input){
        return;
      }
      else{
        std::istringstream stream;
        std::string line;
        while (getline(input, line)){
          if (line.find_first_not_of(" \t\r\n") == std::string::npos) continue;
          Vector3 value(0.0);
          stream.str(line);
          // Empty partitions have no gauges; a trailing newline creates no record.
          // 无测站分区允许空文件，末尾换行不产生额外测站。
          if (!(stream >> value.x >> value.y))
            throw std::runtime_error("Malformed gauge coordinates");
          stream >> value.z;
          gauge_postions.push_back(value);
          gauge_cell_ids.push_back(0);
          gauge_distance2cell.push_back(1e35);
          stream.str(std::string());
          stream.clear();		//clear the istringstream
        }

        // For Cartesian meshes in this codebase, Cell.Centroid is stored as cell corner.
        // To map gauges to the nearest cell centre without changing solver geometry,
        // shift the centroid by (+0.5*cell_size, +0.5*cell_size) during mapping only.
        Scalar half_cell_size = 0;

        auto vol_begin = mesh.Cell.Volume.begin();
        if (vol_begin != mesh.Cell.Volume.end()){
          half_cell_size = Scalar(0.5) * std::sqrt(*vol_begin);
        }
        

        for (auto cell_postions_iter = mesh.Cell.Centroid.begin(); cell_postions_iter < mesh.Cell.Centroid.end(); ++cell_postions_iter){
          Flag index = cell_postions_iter - mesh.Cell.Centroid.begin();
          Vector cell_pos = *cell_postions_iter;
          if (half_cell_size > 0){
            cell_pos.x += half_cell_size;
            cell_pos.y += half_cell_size;
          }
          for (Flag gauge_id = 0; gauge_id < gauge_postions.size(); ++gauge_id){
            Vector distance_vec = gauge_postions[gauge_id] - cell_pos;
            Scalar distance = norm(distance_vec);
            if (distance < gauge_distance2cell[gauge_id]){
              gauge_distance2cell[gauge_id] = distance;
              gauge_cell_ids[gauge_id] = index;
            }
          }
        }
        // Explicit partition maps avoid a second nearest-cell tie decision.
        // 分区显式映射避免再次进行最近格判定时产生平局差异。
        std::string map_name(gauge_pos_filename);
        auto slash=map_name.find_last_of("/\\");
        map_name=(slash==std::string::npos?std::string():map_name.substr(0,slash+1))+"gauges_cell_ids.dat";
        std::ifstream mapping(map_name);
        if(mapping.good()){
          for(size_t j=0;j<gauge_cell_ids.size();++j){
            int id=-1;if(!(mapping>>id)||id<0||id>=int(phi.data.size()))throw std::runtime_error("Invalid explicit gauge cell ID");
            gauge_cell_ids[j]=id;
          }
          std::string extra;if(mapping>>extra)throw std::runtime_error("Extra explicit gauge cell IDs");
        }
        output_file.open(output_filename);
        output_file << std::setprecision(17);
        phi_ptr = phi.data.dev_ptr();
      }
    }

    void write(Scalar t){
      if (gauge_cell_ids.size() > 0){
        output_file << t;
        for (Flag index = 0; index < gauge_cell_ids.size(); ++index){
          T phi_tmp;
          Flag cell_id = gauge_cell_ids[index];
          checkCuda(cudaMemcpy(&phi_tmp, phi_ptr + cell_id, sizeof(T), cudaMemcpyDeviceToHost));
          output_file << " " << phi_tmp;
        }
        output_file << std::endl;
      }
      
    }

  private:
    
    T* phi_ptr;
    fvMeshQueries mesh;
    std::vector<Vector> gauge_postions;
    std::vector<Scalar> gauge_distance2cell;
    std::vector<Flag> gauge_cell_ids;
    std::ofstream output_file;

  };

}



#endif
