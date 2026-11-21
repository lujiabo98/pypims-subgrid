#include "sgs_numerics.h"
// ======================================================================================
// Name                :    High-Performance Integrated Modelling System
// Description         :    This code pack provides a generic framework for developing 
//                          Geophysical CFD software. Legacy name: GeoClasses
// ======================================================================================
// Version             :    1.0.1 
// Author              :    Xilin Xia
// Create Time         :    2014/10/04
// Update Time         :    2020/04/19
// ======================================================================================
// LICENCE: GPLv3 
// ======================================================================================

/*!
  \flie cuda_advection_NSWEs.cu
  \brief Source file for advection of non hydrostatic shallow water equations

  \version 0.1
  \author xilin xia
*/

#include "cuda_advection_NSWEs.h"
#include "cuda_kernel_launch_parameters.h"
//#include "cuda_boundary.h"
#include "riemann.h"

#include <cuda_runtime.h>


namespace GC{


  namespace fv{

    
   #include "cuda_riemann_solvers.cuh"


    __global__ void cuAdvectionNSWEs2ndKernel(Scalar* gravity, Scalar* _gravity_bound, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* u, Vector* _u_bound, Vector* h_gradient, Vector* eta_gradient, Tensor* u_gradient, unsigned int phi_size, Flag* cell_neigbours_dimensions, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Flag* cell_halffacets, unsigned int cell_halffacets_length, Vector* cell_centres, Scalar* cell_volume,  Scalar* face_area, Vector* face_normal, Vector* face_centres, Scalar* h_advection, Vector* hU_advection){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      while(index < phi_size){
        Scalar g_this = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Scalar eta_this = h_this + z_this;
        Vector2 u_this = u[index];
        Vector2 grad_h_this = h_gradient[index];
        Vector2 grad_eta_this = eta_gradient[index];
        Tensor2 grad_u_this = u_gradient[index];
        Scalar volume_this =  cell_volume[index];
        Vector2 cell_centroid_this = cell_centres[index];
        Flag cell_neigbours_number = cell_neigbours_dimensions[index];
        Scalar _h_advection(0.0);
        Vector2 _hU_advection(0.0,0.0);
        for(Flag i = 0; i < cell_neigbours_number; ++i){
          Flag id_face = cell_halffacets[i*cell_halffacets_length+index];
          Vector2 normal = uni(face_normal[id_face]);
          Vector2 shear = uni(perpend(normal));
          Scalar area = face_area[id_face];
          Vector2 face_centroid = face_centres[id_face];
          Vector2 direction_this = face_centroid - cell_centroid_this;
          Scalar _h_this = h_this + dot(grad_h_this,direction_this);
          Scalar _eta_this = eta_this + dot(grad_eta_this,direction_this);
          Scalar _z_this = _eta_this - _h_this;
          Vector2 _u_this = u_this + dot(grad_u_this,direction_this);
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length+index];
          if(!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            Scalar g_neib = gravity[id_neib];
            Scalar h_neib = h[id_neib];
            Scalar z_neib = z[id_neib];
            Scalar eta_neib = h_neib + z_neib;
            Vector2 u_neib = u[id_neib];
            Vector2 grad_h_neib = h_gradient[id_neib];
            Vector2 grad_eta_neib = eta_gradient[id_neib];
            Tensor2 grad_u_neib = u_gradient[id_neib];
            Vector2 cell_centroid_neib = cell_centres[id_neib];
            Vector2 direction_neib = face_centroid - cell_centroid_neib;
            Scalar _h_neib = h_neib + dot(grad_h_neib, direction_neib);
            Scalar _eta_neib = eta_neib + dot(grad_eta_neib, direction_neib);
            Scalar _z_neib = _eta_neib - _h_neib;
            Vector2 _u_neib = u_neib + dot(grad_u_neib, direction_neib);
            Scalar grav = (g_this + g_neib)/2.0;
            Scalar z_face = fmax(_z_this, _z_neib);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(_h_neib + _z_neib - z_face, 0.0);
            Vector2 u_L(dot(_u_this, normal),dot(_u_this, shear));
            Vector2 u_R(dot(_u_neib, normal),dot(_u_neib, shear));
            auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
            Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
            Vector2 _z_flux = -0.5*grav*h_L*h_L*normal + 0.5*g_this*(_eta_this - z_this)*(_eta_this - z_this)*normal;
            _h_advection += flux.h*area/volume_this;
            _hU_advection += (_hU_flux + _z_flux)*area/volume_this;
          }else{
            Flag id_boundary = neib.get_global_id();
            Scalar g_bound = _gravity_bound[id_boundary];
            Scalar h_bound = _h_bound[id_boundary];
            Scalar z_bound = _z_bound[id_boundary];
            Scalar grav = (g_this + g_bound)/2.0;
            Scalar z_face = fmax(_z_this, z_bound);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(h_bound + z_bound - z_face, 0.0);
            Vector2 u_bound = _u_bound[id_boundary];
            Vector2 u_L(dot(_u_this, normal),dot(_u_this, shear));
            Vector2 u_R(dot(u_bound, normal),dot(u_bound, shear));
            auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
            Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
            Vector2 _z_flux = -0.5*grav*h_L*h_L*normal + 0.5*g_this*(_eta_this - z_this)*(_eta_this - z_this)*normal;
            _h_advection += flux.h*area/volume_this;
            _hU_advection += (_hU_flux + _z_flux)*area/volume_this;
          }
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionNSWEs2nd(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionNSWEs2ndKernel<<<BLOCKS_PER_GRID, THREADS_PER_BLOCK>>>(gravity.data.dev_ptr(), gravity.boundary_value.dev_ptr(), h.data.dev_ptr(), h.boundary_value.dev_ptr(), z.data.dev_ptr(), z.boundary_value.dev_ptr(), u.data.dev_ptr(), u.boundary_value.dev_ptr(), h_gradient.data.dev_ptr(), eta_gradient.data.dev_ptr(), u_gradient.data.dev_ptr(), h.data.size(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), mesh->cell_centre_positions.dev_ptr(), mesh->cell_volumes.dev_ptr(), mesh->halffacet_areas.dev_ptr(), mesh->halffacet_normal_directions.dev_ptr(), mesh->halffacet_centre_positions.dev_ptr(), h_advection.data.dev_ptr(), hU_advection.data.dev_ptr());

    }

    __global__ void cuAdvectionNSWEs2ndCurvKernel(Scalar* gravity, Scalar* gravity_bound, Scalar* centrifugal, Scalar* h, Scalar* h_bound, Scalar* z, Scalar* z_bound, Vector* u, Vector* u_bound, Vector* h_gradient, Vector* eta_gradient, Tensor* u_gradient, unsigned int phi_size, Flag* cell_neigbours_dimensions, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Flag* cell_halffacets, unsigned int cell_halffacets_length, Vector* cell_centres, Scalar* cell_volume, Scalar* face_area, Vector* face_normal, Vector* face_centres, Scalar* h_advection, Vector* hU_advection){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      while (index < phi_size){
        Scalar g_this = gravity[index];
        Scalar centrifugal_this = centrifugal[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Scalar eta_this = h_this + z_this;
        Vector2 u_this = u[index];
        Vector2 grad_h_this = h_gradient[index];
        Vector2 grad_eta_this = eta_gradient[index];
        Tensor2 grad_u_this = u_gradient[index];
        Scalar volume_this = cell_volume[index];
        Vector2 cell_centroid_this = cell_centres[index];
        Flag cell_neigbours_number = cell_neigbours_dimensions[index];
        Scalar _h_advection(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < cell_neigbours_number; ++i){
          Flag id_face = cell_halffacets[i*cell_halffacets_length + index];
          Vector2 normal = uni(face_normal[id_face]);
          Vector2 shear = uni(perpend(normal));
          Scalar area = face_area[id_face];
          Vector2 face_centroid = face_centres[id_face];
          Vector2 direction_this = face_centroid - cell_centroid_this;
          Scalar _h_this = h_this + dot(grad_h_this, direction_this);
          Scalar _eta_this = eta_this + dot(grad_eta_this, direction_this);
          Scalar _z_this = _eta_this - _h_this;
          Vector2 _u_this = u_this + dot(grad_u_this, direction_this);
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            Scalar g_neib = gravity[id_neib];
            Scalar h_neib = h[id_neib];
            Scalar z_neib = z[id_neib];
            Scalar eta_neib = h_neib + z_neib;
            Vector2 u_neib = u[id_neib];
            Vector2 grad_h_neib = h_gradient[id_neib];
            Vector2 grad_eta_neib = eta_gradient[id_neib];
            Tensor2 grad_u_neib = u_gradient[id_neib];
            Vector2 cell_centroid_neib = cell_centres[id_neib];
            Vector2 direction_neib = face_centroid - cell_centroid_neib;
            Scalar _h_neib = h_neib + dot(grad_h_neib, direction_neib);
            Scalar _eta_neib = eta_neib + dot(grad_eta_neib, direction_neib);
            Scalar _z_neib = _eta_neib - _h_neib;
            Vector2 _u_neib = u_neib + dot(grad_u_neib, direction_neib);
            Scalar grav = (g_this + g_neib) / 2.0;
            Scalar z_face = fmax(_z_this, _z_neib);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(_h_neib + _z_neib - z_face, 0.0);
            Vector2 u_L(dot(_u_this, normal), dot(_u_this, shear));
            Vector2 u_R(dot(_u_neib, normal), dot(_u_neib, shear));
            auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
            Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
            Vector2 _z_flux = -0.5*(grav + centrifugal_this)*h_L*h_L*normal + 0.5*(g_this + centrifugal_this)*(_eta_this - z_this)*(_eta_this - z_this)*normal;
            _h_advection += flux.h*area / volume_this;
            _hU_advection += (_hU_flux + _z_flux)*area / volume_this;
          }
          else{
            Flag id_boundary = neib.get_global_id();
            Scalar g_bound = gravity_bound[id_boundary];
            Scalar _h_bound = h_bound[id_boundary];
            Scalar _z_bound = z_bound[id_boundary];
            Vector2 _u_bound = u_bound[id_boundary];
            Scalar grav = (g_this + g_bound) / 2.0;
            Scalar z_face = fmax(_z_this, _z_bound);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(_h_bound + _z_bound - z_face, 0.0);
            Vector2 u_L(dot(_u_this, normal), dot(_u_this, shear));
            Vector2 u_R(dot(_u_bound, normal), dot(_u_bound, shear));
            auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
            Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
            Vector2 _z_flux = -0.5*(grav + centrifugal_this)*h_L*h_L*normal + 0.5*(g_this + centrifugal_this)*(_eta_this - z_this)*(_eta_this - z_this)*normal;
            _h_advection += flux.h*area / volume_this;
            _hU_advection += (_hU_flux + _z_flux)*area / volume_this;
          }
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionNSWEs2ndCurv(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& centrifugal, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionNSWEs2ndCurvKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(), gravity.boundary_value.dev_ptr(), centrifugal.data.dev_ptr(), h.data.dev_ptr(), h.boundary_value.dev_ptr(), z.data.dev_ptr(), z.boundary_value.dev_ptr(), u.data.dev_ptr(), u.boundary_value.dev_ptr(), h_gradient.data.dev_ptr(), eta_gradient.data.dev_ptr(), u_gradient.data.dev_ptr(), h.data.size(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), mesh->cell_centre_positions.dev_ptr(), mesh->cell_volumes.dev_ptr(), mesh->halffacet_areas.dev_ptr(), mesh->halffacet_normal_directions.dev_ptr(), mesh->halffacet_centre_positions.dev_ptr(), h_advection.data.dev_ptr(), hU_advection.data.dev_ptr());


    }

    __global__ void cuAdvectionNSWEsOrderReducerCartesianKernel(Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* h_gradient, Vector* eta_gradient, Tensor2* u_grad,  unsigned int phi_size, Flag* cell_neigbours_dimensions, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Flag* cell_halffacets, unsigned int cell_halffacets_length, Vector* cell_centres, Vector* face_normal, Vector* face_centres){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      while (index < phi_size){
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Scalar eta_this = h_this + z_this;
        Vector2 grad_h_this = h_gradient[index];
        Vector2 grad_eta_this = eta_gradient[index];
        Vector2 cell_centroid_this = cell_centres[index];
        Flag cell_neigbours_number = cell_neigbours_dimensions[index];
        Scalar H[4];
        Scalar ratio_x = 1.0;
        Scalar ratio_y = 1.0;
        for (Flag i = 0; i < cell_neigbours_number; ++i){
          Flag id_face = cell_halffacets[i*cell_halffacets_length + index];
          Vector2 normal = uni(face_normal[id_face]);
          Vector2 face_centroid = face_centres[id_face];
          Vector2 direction_this = face_centroid - cell_centroid_this;         
          Scalar _h_this = h_this + dot(grad_h_this, direction_this);
          Scalar _eta_this = eta_this + dot(grad_eta_this, direction_this);
          Scalar _z_this = _eta_this - _h_this;
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            Scalar h_neib = h[id_neib];
            Scalar z_neib = z[id_neib];
            Scalar eta_neib = h_neib + z_neib;
            Vector2 grad_h_neib = h_gradient[id_neib];
            Vector2 grad_eta_neib = eta_gradient[id_neib];
            Vector2 cell_centroid_neib = cell_centres[id_neib];
            Vector2 direction_neib = face_centroid - cell_centroid_neib;
            Scalar _h_neib = h_neib + dot(grad_h_neib, direction_neib);
            Scalar _eta_neib = eta_neib + dot(grad_eta_neib, direction_neib);
            Scalar _z_neib = _eta_neib - _h_neib;
            Scalar z_face = fmax(_z_this, _z_neib);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            H[i] = h_L;
          }
          else{
            Flag id_boundary = neib.get_global_id();
            Scalar h_bound = _h_bound[id_boundary];
            Scalar z_bound = _z_bound[id_boundary];
            Scalar z_face = fmax(_z_this, z_bound);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(h_bound + z_bound - z_face, 0.0);
            H[i] = h_L;
          }
        }
        Scalar sum_h_x = H[1] + H[3];
        Scalar sum_h_y = H[0] + H[2];
        if(fabs(h_this) >= 1e-10){
          ratio_x = sum_h_x/h_this;
          ratio_y = sum_h_y/h_this;
        } 
        Scalar grad_eta = dot(grad_eta_this, grad_eta_this);
        if ((ratio_x <= 0.1 || ratio_y <= 0.1 ) && grad_eta >= 1e-10){
          h_gradient[index] = 0.0;
          eta_gradient[index] = 0.0;
          u_grad[index] = 0.0;
        }
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionNSWEs2ndRobust(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionNSWEsOrderReducerCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(h.data.dev_ptr(), h.boundary_value.dev_ptr(), z.data.dev_ptr(), z.boundary_value.dev_ptr(), h_gradient.data.dev_ptr(), eta_gradient.data.dev_ptr(), u_gradient.data.dev_ptr(), h.data.size(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), mesh->cell_centre_positions.dev_ptr(), mesh->halffacet_normal_directions.dev_ptr(), mesh->halffacet_centre_positions.dev_ptr());

      cuAdvectionNSWEs2ndKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(), gravity.boundary_value.dev_ptr(), h.data.dev_ptr(), h.boundary_value.dev_ptr(), z.data.dev_ptr(), z.boundary_value.dev_ptr(), u.data.dev_ptr(), u.boundary_value.dev_ptr(), h_gradient.data.dev_ptr(), eta_gradient.data.dev_ptr(), u_gradient.data.dev_ptr(), h.data.size(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), mesh->cell_centre_positions.dev_ptr(), mesh->cell_volumes.dev_ptr(), mesh->halffacet_areas.dev_ptr(), mesh->halffacet_normal_directions.dev_ptr(), mesh->halffacet_centre_positions.dev_ptr(), h_advection.data.dev_ptr(), hU_advection.data.dev_ptr());

    }


    void cuAdvectionNSWEs2ndRobustCurv(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& centrifugal, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionNSWEsOrderReducerCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(h.data.dev_ptr(), h.boundary_value.dev_ptr(), z.data.dev_ptr(), z.boundary_value.dev_ptr(), h_gradient.data.dev_ptr(), eta_gradient.data.dev_ptr(), u_gradient.data.dev_ptr(), h.data.size(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), mesh->cell_centre_positions.dev_ptr(), mesh->halffacet_normal_directions.dev_ptr(), mesh->halffacet_centre_positions.dev_ptr());

      cuAdvectionNSWEs2ndCurvKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(), gravity.boundary_value.dev_ptr(), centrifugal.data.dev_ptr(), h.data.dev_ptr(), h.boundary_value.dev_ptr(), z.data.dev_ptr(), z.boundary_value.dev_ptr(), u.data.dev_ptr(), u.boundary_value.dev_ptr(), h_gradient.data.dev_ptr(), eta_gradient.data.dev_ptr(), u_gradient.data.dev_ptr(), h.data.size(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), mesh->cell_centre_positions.dev_ptr(), mesh->cell_volumes.dev_ptr(), mesh->halffacet_areas.dev_ptr(), mesh->halffacet_normal_directions.dev_ptr(), mesh->halffacet_centre_positions.dev_ptr(), h_advection.data.dev_ptr(), hU_advection.data.dev_ptr());

    }


    __global__ void cuAdvectionNSWEs2ndFastKernel1(Scalar* gravity, Scalar* _gravity_bound, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* u, Vector* _u_bound, Vector* h_gradient, Vector* eta_gradient, Tensor* u_gradient, unsigned int phi_size, Flag* cell_neigbours_dimensions, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Flag* cell_halffacets, unsigned int cell_halffacets_length, Vector* cell_centres, Scalar* cell_volume, Scalar* face_area, Vector* face_normal, Vector* face_centres, Scalar* h_flux, Vector* hU_flux){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      while (index < phi_size){
        Scalar g_this = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Scalar eta_this = h_this + z_this;
        Vector2 u_this = u[index];
        Vector2 grad_h_this = h_gradient[index];
        Vector2 grad_eta_this = eta_gradient[index];
        Tensor2 grad_u_this = u_gradient[index];
        Scalar volume_this = cell_volume[index];
        Vector2 cell_centroid_this = cell_centres[index];
        Flag cell_neigbours_number = cell_neigbours_dimensions[index];
        for (Flag i = 0; i < cell_neigbours_number; ++i){
          Flag id_face = cell_halffacets[i*cell_halffacets_length + index];
          Vector2 normal = uni(face_normal[id_face]);
          Vector2 shear = uni(perpend(normal));
          Scalar area = face_area[id_face];
          Vector2 face_centroid = face_centres[id_face];
          Vector2 direction_this = face_centroid - cell_centroid_this;
          Scalar _h_this = h_this + dot(grad_h_this, direction_this);
          Scalar _eta_this = eta_this + dot(grad_eta_this, direction_this);
          Scalar _z_this = _eta_this - _h_this;
          Vector2 _u_this = u_this + dot(grad_u_this, direction_this);
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            Flag neib_faceid = neib.get_local_id();
            Flag id_neib_face = cell_halffacets[neib_faceid*cell_halffacets_length + id_neib];
            if (index < id_neib){
              Scalar g_neib = gravity[id_neib];
              Scalar h_neib = h[id_neib];
              Scalar z_neib = z[id_neib];
              Scalar eta_neib = h_neib + z_neib;
              Vector2 u_neib = u[id_neib];
              Vector2 grad_h_neib = h_gradient[id_neib];
              Vector2 grad_eta_neib = eta_gradient[id_neib];
              Tensor2 grad_u_neib = u_gradient[id_neib];
              Vector2 cell_centroid_neib = cell_centres[id_neib];
              Scalar volume_neib = cell_volume[id_neib];
              Vector2 direction_neib = face_centroid - cell_centroid_neib;
              Scalar _h_neib = h_neib + dot(grad_h_neib, direction_neib);
              Scalar _eta_neib = eta_neib + dot(grad_eta_neib, direction_neib);
              Scalar _z_neib = _eta_neib - _h_neib;
              Vector2 _u_neib = u_neib + dot(grad_u_neib, direction_neib);
              Scalar grav = (g_this + g_neib) / 2.0;
              Scalar z_face = fmax(_z_this, _z_neib);
              Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
              Scalar h_R = fmax(_h_neib + _z_neib - z_face, 0.0);
              Vector2 u_L(dot(_u_this, normal), dot(_u_this, shear));
              Vector2 u_R(dot(_u_neib, normal), dot(_u_neib, shear));
              auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
              Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
              Vector2 _z_flux_this = -0.5*grav*h_L*h_L*normal + 0.5*g_this*(_eta_this - z_this)*(_eta_this - z_this)*normal;
              h_flux[id_face] = flux.h*area / volume_this;
              hU_flux[id_face] = (_hU_flux + _z_flux_this)*area / volume_this;
              Vector2 _z_flux_neib = -0.5*grav*h_R*h_R*normal + 0.5*g_neib*(_eta_neib - z_neib)*(_eta_neib - z_neib)*normal;
              h_flux[id_neib_face] = -1.0*flux.h*area / volume_neib;
              hU_flux[id_neib_face] = -1.0*(_hU_flux + _z_flux_neib)*area / volume_neib;
            }
          }
          else{
            Flag id_boundary = neib.get_global_id();
            Scalar g_bound = _gravity_bound[id_boundary];
            Scalar h_bound = _h_bound[id_boundary];
            Scalar z_bound = _z_bound[id_boundary];
            Scalar grav = (g_this + g_bound) / 2.0;
            Scalar z_face = fmax(_z_this, z_bound);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(h_bound + z_bound - z_face, 0.0);
            Vector2 u_bound = _u_bound[id_boundary];
            Vector2 u_L(dot(_u_this, normal), dot(_u_this, shear));
            Vector2 u_R(dot(u_bound, normal), dot(u_bound, shear));
            auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
            Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
            Vector2 _z_flux = -0.5*grav*h_L*h_L*normal + 0.5*g_this*(_eta_this - z_this)*(_eta_this - z_this)*normal;
            h_flux[id_face] = flux.h*area / volume_this;
            hU_flux[id_face] = (_hU_flux + _z_flux)*area / volume_this;
          }
        }
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }

    __global__ void cuAdvectionNSWEs2ndFastKernel2(Scalar* h_flux, Vector* hU_flux, Flag* cell_neigbours_dimensions, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Flag* cell_halffacets, unsigned int cell_halffacets_length, Scalar* h_advection, Vector* hU_advection, unsigned int cell_list_size){
      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      while (index < cell_list_size){
        Flag cell_neigbours_number = cell_neigbours_dimensions[index];
        Scalar _h_advection(0.0);
        Vector _hU_advection(0.0);
        for (Flag i = 0; i < cell_neigbours_number; ++i){
          Flag id_face = cell_halffacets[i*cell_halffacets_length + index];
          _h_advection += h_flux[id_face];
          _hU_advection += hU_flux[id_face];
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionNSWEs2ndFast(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_halffacet>& h_flux, cuFvMappedField<Vector, on_halffacet>& hU_flux, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionNSWEs2ndFastKernel1 << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(), gravity.boundary_value.dev_ptr(), h.data.dev_ptr(), h.boundary_value.dev_ptr(), z.data.dev_ptr(), z.boundary_value.dev_ptr(), u.data.dev_ptr(), u.boundary_value.dev_ptr(), h_gradient.data.dev_ptr(), eta_gradient.data.dev_ptr(), u_gradient.data.dev_ptr(), h.data.size(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), mesh->cell_centre_positions.dev_ptr(), mesh->cell_volumes.dev_ptr(), mesh->halffacet_areas.dev_ptr(), mesh->halffacet_normal_directions.dev_ptr(), mesh->halffacet_centre_positions.dev_ptr(), h_flux.data.dev_ptr(), hU_flux.data.dev_ptr());
      cuAdvectionNSWEs2ndFastKernel2 << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(h_flux.data.dev_ptr(), hU_flux.data.dev_ptr(), mesh->cell_neighbours.dims_dev_ptr(), mesh->cell_neighbours.dev_ptr(), mesh->cell_neighbours.length(), mesh->cell_halffacets.dev_ptr(), mesh->cell_halffacets.length(), h_advection.data.dev_ptr(), hU_advection.data.dev_ptr(), h_advection.data.size());

    }

    __global__ void cuAdvectionMSWEsKernel(Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, Flag* cell_neigbours_dimensions, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Flag* cell_halffacets, unsigned int cell_halffacets_length, Scalar* cell_volume, Scalar* face_area, Vector* face_normal, Scalar* h_advection, Vector* hU_advection, Scalar* dt_mass){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      const Scalar h_small = (Scalar)1.0e-10;
      while (index < phi_size){
        Scalar g = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Scalar eta_this = h_this + z_this;
        Scalar X_this = h_this / eta_this;
        Vector2 hU_this = hU[index];
        Vector2 u_this = 0.0;
        if (h_this < h_small){
          u_this = 0.0;
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume_this = cell_volume[index];
        Flag cell_neigbours_number = cell_neigbours_dimensions[index];
        Scalar _h_advection(0.0);
        Scalar _h_advection_constraint(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < cell_neigbours_number; ++i){
          Flag id_face = cell_halffacets[i*cell_halffacets_length + index];
          Vector2 normal = uni(face_normal[id_face]);
          Vector2 shear = uni(perpend(normal));
          Scalar area = face_area[id_face];
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar h_neib = 0.0;
          Scalar z_neib = 0.0;
          Vector2 hU_neib = 0.0;
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
          }
          else{
            Flag id_boundary = neib.get_global_id();
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            hU_neib = _hU_bound[id_boundary];
          }
          Scalar eta_neib = h_neib + z_neib;
          Scalar X_neib = h_neib / eta_neib;
          Vector2 u_neib = 0.0;
          if (h_neib < h_small){
            u_neib = 0.0;
          }
          else{
            u_neib = hU_neib / h_neib;
          }
          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          auto flux = cuHLLCRiemannSolverMSWEs(g,0.0, ScalarRiemannState(h_this, h_neib), ScalarRiemannState(eta_this, eta_neib), VectorRiemannState(u_L, u_R));
          Scalar eta_f, X_f;
          if (flux.h > 0){
            eta_f = eta_this;
            X_f = X_this;
          }
          else{
            eta_f = eta_neib;
            X_f = X_neib;
          }
          Scalar _h_flux = flux.h*X_f;
          Vector2 _hU_flux = (flux.q.x*normal + flux.q.y*shear)*X_f;
          Vector2 _z_flux = -0.5*g*eta_this*eta_f*(X_f - X_this)*normal;
          _h_advection += _h_flux*area / volume_this;
          _h_advection_constraint += fmax(0.0, _h_flux)*area / volume_this;
          _hU_advection += (_hU_flux + _z_flux)*area / volume_this;
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        if (_h_advection_constraint <= 1e-10){
          dt_mass[index] = 1e35;
        }
        else{
          dt_mass[index] = eta_this / _h_advection_constraint;
        }
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionMSWEs(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, cuFvMappedField<Scalar, on_cell>& dt_mass){

      auto mesh = h.mesh;

      cuAdvectionMSWEsKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dims_dev_ptr(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_halffacets.dev_ptr(),
        mesh->cell_halffacets.length(),
        mesh->cell_volumes.dev_ptr(),
        mesh->halffacet_areas.dev_ptr(),
        mesh->halffacet_normal_directions.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr(),
        dt_mass.data.dev_ptr());
    }

    __global__ void cuAdvectionSWEsCartesianKernel(Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Vector* cell_centres, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection, SGS_Data sgs_data, ShortTripleFlag* h_type, ShortTripleFlag* hu_type){
 for(unsigned index=blockIdx.x*blockDim.x+threadIdx.x;index<phi_size;index+=blockDim.x*gridDim.x)
  GC::sgs::cartesian_cell(index,gravity,h,_h_bound,z,_z_bound,hU,_hU_bound,phi_size,cell_neigbours,cell_neighbours_length,cell_centres,cell_volume,h_advection,hU_advection,sgs_data,h_type,hu_type,CudaSGSLookup{});
}

    // Every internal SGS face has one canonical N/E owner, even on one device.
    // Read N/E slots and write S/W slots only: there is no inter-block write race.
    // One halo row suffices because the donor face uses its adjacent physical cell.
    // 所有 SGS 内面均由固定的北/东侧半面给出通量，单卡也使用相同规则。
    // 仅读北/东槽、仅写南/西槽，避免线程块间读写竞争；一行晕区已包含所需相邻物理格。
    __global__ void sgsCanonicalFaces(unsigned n,ShortDualHandle* neighbours,unsigned stride,SGS_Data s) {
      for(unsigned j=blockIdx.x*blockDim.x+threadIdx.x;j<n;j+=blockDim.x*gridDim.x) {
        for(unsigned k=0;k<4;k+=3) {
          auto nb=neighbours[k*stride+j];
          if(nb.is_boundary())continue;
          unsigned source=4*nb.get_global_id()+(k==0?2:1),target=4*j+k;
          sgs_receive_face(s,target,s.audit_face_flux[source],s.riemann_face_momentum[source].x,
                           s.riemann_face_momentum[source].y,s.face_wet_width[source]);
          if(s.audit_local_faces)s.audit_local_faces[24*target+20]=s.audit_local_faces[24*source+20];
        }
      }
    }

    // A shared donor draining factor preserves volume across an internal face.
    // Restrict only cells whose outgoing volume exceeds their available storage.
    // 内面共享供水格限制因子，仅在出流水量超过可用储水时限制，以保持体积守恒。
    __global__ void sgsDrainingFactors(Scalar* h,Scalar* area,unsigned n,SGS_Data s) {for(unsigned j=blockIdx.x*blockDim.x+threadIdx.x;j<n;j+=blockDim.x*gridDim.x) GC::sgs::draining_cell(j,h,area,n,s);}
    __global__ void sgsApplyDraining(Scalar* area,unsigned n,ShortDualHandle* neighbours,unsigned stride,
                                     Scalar* dh,Vector* dq,SGS_Data s) {for(unsigned j=blockIdx.x*blockDim.x+threadIdx.x;j<n;j+=blockDim.x*gridDim.x) GC::sgs::limited_cell(j,area,n,neighbours,stride,dh,dq,s);}

    void cuAdvectionSWEsCartesianRaw(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, SGS_Data sgs_data){

      auto mesh = h.mesh;

      cuAdvectionSWEsCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_centre_positions.dev_ptr(),
        mesh->cell_volumes.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr(),
        sgs_data, h.boundary.dev_ptr(), hU.boundary.dev_ptr());
      if(sgs_data.use_sgs && sgs_data.riemann_face_momentum)
        sgsCanonicalFaces<<<BLOCKS_PER_GRID,THREADS_PER_BLOCK>>>(h.data.size(),
          mesh->cell_neighbours.dev_ptr(),mesh->cell_neighbours.length(),sgs_data);
    }

    void cuSGSDrainingFactors(cuFvMappedField<Scalar,on_cell>& h,SGS_Data s){
      if(s.use_sgs && s.draining_factor)
        sgsDrainingFactors<<<BLOCKS_PER_GRID,THREADS_PER_BLOCK>>>(h.data.dev_ptr(),h.mesh->cell_volumes.dev_ptr(),h.data.size(),s);
    }
    void cuSGSApplyDraining(cuFvMappedField<Scalar,on_cell>& h,cuFvMappedField<Scalar,on_cell>& dh,cuFvMappedField<Vector,on_cell>& dq,SGS_Data s){
      if((s.use_sgs && s.draining_factor)||s.riemann_face_momentum)
        sgsApplyDraining<<<BLOCKS_PER_GRID,THREADS_PER_BLOCK>>>(h.mesh->cell_volumes.dev_ptr(),h.data.size(),h.mesh->cell_neighbours.dev_ptr(),h.mesh->cell_neighbours.length(),dh.data.dev_ptr(),dq.data.dev_ptr(),s);
    }
    void cuAdvectionSWEsCartesian(cuFvMappedField<Scalar,on_cell>& g,cuFvMappedField<Scalar,on_cell>& h,cuFvMappedField<Scalar,on_cell>& z,cuFvMappedField<Vector,on_cell>& hu,cuFvMappedField<Scalar,on_cell>& dh,cuFvMappedField<Vector,on_cell>& dq,SGS_Data s){
      cuAdvectionSWEsCartesianRaw(g,h,z,hu,dh,dq,s);
      cuSGSDrainingFactors(h,s);
      cuSGSApplyDraining(h,dh,dq,s);
    }


    //Record flux
    __global__ void cuAdvectionSWEsRFCartesianKernel(Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection, Vector* hU_EW, Vector* hU_NS){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      const Scalar h_small = (Scalar)1.0e-10;
      Vector2 face_normal[4];
      face_normal[0] = Vector2(0.0, -1.0);
      face_normal[1] = Vector2(1.0, 0.0);
      face_normal[2] = Vector2(0.0, 1.0);
      face_normal[3] = Vector2(-1.0, 0.0);
      while (index < phi_size){
        Scalar g = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Vector2 hU_this = hU[index];
        Vector2 u_this = 0.0;
        if (h_this < h_small){
          u_this = 0.0;
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume = cell_volume[index];
        Scalar area = sqrt(volume);
        Scalar _h_advection(0.0);
        Scalar _h_advection_constraint(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar h_neib = 0.0;
          Scalar z_neib = 0.0;
          Vector2 hU_neib = 0.0;
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
          }
          else{
            Flag id_boundary = neib.get_global_id();
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            //z_neib = z_this;
            hU_neib = _hU_bound[id_boundary];
          }
          if (h_this < h_small && h_neib < h_small){
            continue;
          }
          Vector2 normal = face_normal[i];
          Vector2 shear = uni(perpend(normal));
          Vector2 u_neib = 0.0;
          if (h_neib < h_small){
            u_neib = 0.0;
          }
          else{
            u_neib = hU_neib / h_neib;
          }
          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          Scalar z_f = fmax(z_this, z_neib);
          Scalar h_L = fmax(0.0, h_this + z_this - z_f);
          Scalar h_R = fmax(0.0, h_neib + z_neib - z_f);
          auto flux = cuHLLCRiemannSolverSWEs(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
          Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
          Vector2 _z_flux = -0.5*g*h_L*h_L*normal;
          _h_advection += flux.h*area / volume;
          if(i == 0){
            hU_NS[index].y = flux.h;
          }
          if(i == 2){
            hU_NS[index].x = flux.h;
          }
          if(i == 1){
            hU_EW[index].x = flux.h;
          }
          if(i == 3){
            hU_EW[index].y = flux.h;
          }
          _hU_advection += (_hU_flux + _z_flux)*area / volume;
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionSWEsRFCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, cuFvMappedField<Vector, on_cell>& hU_EW, cuFvMappedField<Vector, on_cell>& hU_NS){

      auto mesh = h.mesh;

      cuAdvectionSWEsRFCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_volumes.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr(),
        hU_EW.data.dev_ptr(),
        hU_NS.data.dev_ptr());
    }



    __global__ void cuAdvectionSWEsAPCartesianKernel(Scalar* manning, Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      const Scalar h_small = (Scalar)1.0e-10;
      Vector2 face_normal[4];
      face_normal[0] = Vector2(0.0, -1.0);
      face_normal[1] = Vector2(1.0, 0.0);
      face_normal[2] = Vector2(0.0, 1.0);
      face_normal[3] = Vector2(-1.0, 0.0);
      while (index < phi_size){
        Scalar manning_this = manning[index];
        Scalar g = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Vector2 hU_this = hU[index];
        Vector2 u_this = 0.0;
        if (h_this < h_small){
          u_this = 0.0;
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume = cell_volume[index];
        Scalar area = sqrt(volume);
        Scalar _h_advection(0.0);
        Scalar _h_advection_constraint(0.0);
        Scalar Tr_this = sqrt(g*h_this)/(2.0*g*pow(manning_this,2)*norm(u_this)*pow(h_this,-4.0/3.0))/area;
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar h_neib = 0.0;
          Scalar z_neib = 0.0;
          Vector2 hU_neib = 0.0;
          Scalar manning_neib = 0.0;
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
            manning_neib = manning[id_neib];   
          }
          else{
            Flag id_boundary = neib.get_global_id();
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            hU_neib = _hU_bound[id_boundary];
            manning_neib = manning[id_boundary];   
          }
          if (h_this < h_small && h_neib < h_small){
            continue;
          }
          Vector2 normal = face_normal[i];
          Vector2 shear = uni(perpend(normal));
          Vector2 u_neib = 0.0;
          if (h_neib < h_small){
            u_neib = 0.0;
          }
          else{
            u_neib = hU_neib / h_neib;
          }
          Scalar Tr_neib = sqrt(g*h_neib)/(2.0*g*pow(manning_neib,2)*norm(u_neib)*pow(h_neib,-4.0/3.0))/area;          
          Scalar Tr = fmin(1.0, (Tr_this + Tr_neib)*0.5);
          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          Scalar z_f = fmax(z_this, z_neib);
          Scalar h_L = fmax(0.0, h_this + z_this - z_f);
          Scalar h_R = fmax(0.0, h_neib + z_neib - z_f);
          auto flux = cuHLLCRiemannSolverSWEs(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
          auto flux_relaxation = cuLaxFriedrichsRiemannSolverSWEs(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));          
          Scalar _h_flux = (1.0 - Tr)*flux_relaxation.h + Tr*flux.h;
          Vector2 _hU_flux = (1.0 - Tr)*(flux_relaxation.q.x*normal + flux_relaxation.q.y*shear) + Tr*(flux.q.x*normal + flux.q.y*shear);
          Vector2 _z_flux = -0.5*g*h_L*h_L*normal;
          _h_advection += _h_flux*area / volume;
          _hU_advection += (_hU_flux + _z_flux)*area / volume;
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }


    void cuAdvectionSWEsAPCartesian(cuFvMappedField<Scalar, on_cell>& manning, cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionSWEsAPCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(
        manning.data.dev_ptr(),
        gravity.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_volumes.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr());
    }


    __global__ void cuAdvectionMSWEsCartesianKernel(Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* z_gradient, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection, SGS_Data sgs_data){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      const Scalar h_small = (Scalar)1.0e-10;
      const Scalar area_small = (Scalar)0.05; // m^2, SGS face wetted-area threshold for dry/wet
      const Scalar eps = (Scalar)1e-10;
      Vector2 face_normal[4];
      Vector2 face_shear[4];
      face_normal[0] = Vector2(0.0, -1.0); // bottom face
      face_normal[1] = Vector2(1.0, 0.0);  // right
      face_normal[2] = Vector2(0.0, 1.0);  // top
      face_normal[3] = Vector2(-1.0, 0.0); // left
      face_shear[0] = Vector2(1.0, 0.0);   // bottom
      face_shear[1] = Vector2(0.0, 1.0);   // right
      face_shear[2] = Vector2(-1.0, 0.0);  // top
      face_shear[3] = Vector2(0.0, -1.0);  // left
      while (index < phi_size){
        Scalar g_this = gravity[index];
        Scalar h_this = h[index];  // current cell depth
        Scalar z_this = z[index];  // current cell bed elevation
        Vector2 _z_gradient_this = z_gradient[index];  // current cell bed elevation gradient
        
        Scalar eta_this;
        if (sgs_data.use_sgs) {
            Scalar vol = h_this * cell_volume[index];
            Scalar max_vol = sgs_data.d_cell_max_vol[index];
          if (max_vol <= 1e-12) {
            eta_this = h_this + z_this;
          }
          else if (vol >= max_vol) {
                eta_this = sgs_data.d_cell_max_z[index] + (vol - max_vol) / cell_volume[index];
            } else {
                float u = (vol / max_vol) * (sgs_data.num_levels - 1) + 0.5f;
            eta_this = tex2D<float>(sgs_data.tex_z_from_vol, u, index + 0.5f);
            }
        } else {
            eta_this = h_this + z_this;
        }

        Vector2 hU_this = hU[index];  // current cell momentum
        Vector2 u_this = 0.0;  // current cell velocity
        if (h_this < h_small){
          u_this = 0.0;
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume = cell_volume[index];  // current cell area
        Scalar area = sqrt(volume);          // cell edge length
        Scalar _h_advection(0.0);
        Scalar _h_advection_constraint(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          Vector2 normal = face_normal[i];
          Vector2 shear = face_shear[i];
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar g_neib = 0.0;
          Scalar h_neib = 0.0;
          Scalar z_neib = 0.0;
          Vector2 hU_neib = 0.0;
          Vector2 _z_gradient_neib = 0.0;
          Scalar eta_neib;

          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            g_neib = gravity[id_neib];
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
            _z_gradient_neib = z_gradient[id_neib];
            
            if (sgs_data.use_sgs) {
                Scalar vol_neib = h_neib * cell_volume[id_neib];
                Scalar max_vol_neib = sgs_data.d_cell_max_vol[id_neib];
              if (max_vol_neib <= 1e-12) {
                eta_neib = z_neib + h_neib;
              }
              else if (vol_neib >= max_vol_neib) {
                    eta_neib = sgs_data.d_cell_max_z[id_neib] + (vol_neib - max_vol_neib) / cell_volume[id_neib];
                } else {
                    float u = (vol_neib / max_vol_neib) * (sgs_data.num_levels - 1) + 0.5f;
                eta_neib = tex2D<float>(sgs_data.tex_z_from_vol, u, id_neib + 0.5f);
                }
            } else {
                eta_neib = z_neib + h_neib;
            }
          }
          else{
            Flag id_boundary = neib.get_global_id();
            g_neib = g_this;
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            hU_neib = _hU_bound[id_boundary];
            eta_neib = z_neib + h_neib;
          }
          if (h_this < h_small && h_neib < h_small){
            continue;
          }
          Vector2 u_neib = 0.0;
          if (h_neib < h_small){
            u_neib = 0.0;
          }
          else{
            u_neib = hU_neib / h_neib;
          }

          // bed elevation reconstruction at the face
          Vector2 direction_this = 0.5*normal*area;
          Vector2 direction_neib = -0.5*normal*area;
          Scalar _z_this = z_this + dot(_z_gradient_this, direction_this);
          Scalar _z_neib = z_neib + dot(_z_gradient_neib, direction_neib);
          Scalar z_f = fmax(z_this, z_neib);

          // Default: coarse-grid face length.
          Scalar Lw_flux = area;

          // water surface elevation reconstruction at the face
          Scalar delta_z = 0.0;
          Scalar dz_clip = _z_neib - _z_this;
          if (neib.is_boundary()){
            dz_clip = 0.0;
          }
          Scalar dz = z_neib - z_this - dz_clip;
          Scalar deta_this = fmax(0.0, fmin(dz, eta_neib - eta_this));
          Scalar deta_neib = fmax(0.0, fmin(-dz, - eta_neib + eta_this));

          // reconstructed water surface elevation at the face
          Scalar eta_L = eta_this + deta_this;
          Scalar eta_R = eta_neib + deta_neib;
          Scalar h_L = fmax(0.0, eta_L - z_f);
          Scalar h_R = fmax(0.0, eta_R - z_f);

          // Store coarse-grid reconstructed depths for boundary-face dry/wet fallback.
          const Scalar h_L_coarse = h_L;
          const Scalar h_R_coarse = h_R;

          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          Scalar g = 0.5*(g_this + g_neib);
          if (sgs_data.use_sgs) {
            float face_min_z = 0.0f;
            float face_max_z = 0.0f;
            float face_max_area = 0.0f;
            float face_max_width = 0.0f;
            cudaTextureObject_t tex_area = 0;
            cudaTextureObject_t tex_width = 0;
            int row_idx = index;
            bool valid_face = false;

            if (i == 1) { // Right (East)
              tex_area = sgs_data.tex_face_e_area;
              tex_width = sgs_data.tex_face_e_width;
              face_min_z = sgs_data.d_face_e_min_z[row_idx];
              face_max_z = sgs_data.d_face_e_max_z[row_idx];
              face_max_area = sgs_data.d_face_e_max_area[row_idx];
              face_max_width = sgs_data.d_face_e_max_width[row_idx];
              valid_face = true;
            } else if (i == 3) { // Left (West)
              tex_area = sgs_data.tex_face_w_area;
              tex_width = sgs_data.tex_face_w_width;
              face_min_z = sgs_data.d_face_w_min_z[row_idx];
              face_max_z = sgs_data.d_face_w_max_z[row_idx];
              face_max_area = sgs_data.d_face_w_max_area[row_idx];
              face_max_width = sgs_data.d_face_w_max_width[row_idx];
              valid_face = true;
            } else if (i == 2) { // Top (North)
              tex_area = sgs_data.tex_face_n_area;
              tex_width = sgs_data.tex_face_n_width;
              face_min_z = sgs_data.d_face_n_min_z[row_idx];
              face_max_z = sgs_data.d_face_n_max_z[row_idx];
              face_max_area = sgs_data.d_face_n_max_area[row_idx];
              face_max_width = sgs_data.d_face_n_max_width[row_idx];
              valid_face = true;
            } else if (i == 0) { // Bottom (South)
              tex_area = sgs_data.tex_face_s_area;
              tex_width = sgs_data.tex_face_s_width;
              face_min_z = sgs_data.d_face_s_min_z[row_idx];
              face_max_z = sgs_data.d_face_s_max_z[row_idx];
              face_max_area = sgs_data.d_face_s_max_area[row_idx];
              face_max_width = sgs_data.d_face_s_max_width[row_idx];
              valid_face = true;
            }

            if (valid_face) {
              float area_L = 0.0f;
              float area_R = 0.0f;

              float width_L = 0.0f;
              float width_R = 0.0f;

              if (eta_L >= face_max_z) {
                width_L = face_max_width;
                area_L = face_max_area + (eta_L - face_max_z) * face_max_width;
              } else if (eta_L <= face_min_z) {
                area_L = 0.0f;
                width_L = 0.0f;
              } else {
                float u_tex_L = (eta_L - face_min_z) / (face_max_z - face_min_z) * (sgs_data.num_levels - 1) + 0.5f;
                area_L = tex2D<float>(tex_area, u_tex_L, row_idx + 0.5f);
                width_L = tex2D<float>(tex_width, u_tex_L, row_idx + 0.5f);
              }

              if (eta_R >= face_max_z) {
                width_R = face_max_width;
                area_R = face_max_area + (eta_R - face_max_z) * face_max_width;
              } else if (eta_R <= face_min_z) {
                area_R = 0.0f;
                width_R = 0.0f;
              } else {
                float u_tex_R = (eta_R - face_min_z) / (face_max_z - face_min_z) * (sgs_data.num_levels - 1) + 0.5f;
                area_R = tex2D<float>(tex_area, u_tex_R, row_idx + 0.5f);
                width_R = tex2D<float>(tex_width, u_tex_R, row_idx + 0.5f);
              }

              if ((Scalar)area_L <= area_small && (Scalar)area_R <= area_small) {
                // Same rationale as in cuAdvectionSWEsCartesianKernel: on boundary faces (especially fall
                // boundaries that impose dry ghost states), SGS wetted-area can remain below threshold and
                // effectively close the boundary by skipping flux. Use coarse-depth-based effective area
                // on boundary faces to keep SGS closer to the non-SGS behavior.
                Scalar area_L_eff = (Scalar)area_L;
                Scalar area_R_eff = (Scalar)area_R;
                if (neib.is_boundary()) {
                  area_L_eff = fmax(area_L_eff, h_L_coarse * area);
                  area_R_eff = fmax(area_R_eff, h_R_coarse * area);
                }
                if (area_L_eff <= area_small && area_R_eff <= area_small) {
                  continue;
                }
              }

              const Scalar Lw_L = (Scalar)width_L;
              const Scalar Lw_R = (Scalar)width_R;

              if ((Scalar)area_L > area_small && Lw_L > eps) {
                h_L = (Scalar)area_L / Lw_L;
              } else {
                h_L = (Scalar)0.0;
                u_L = Vector2(0.0, 0.0);
              }

              if ((Scalar)area_R > area_small && Lw_R > eps) {
                h_R = (Scalar)area_R / Lw_R;
              } else {
                h_R = (Scalar)0.0;
                u_R = Vector2(0.0, 0.0);
              }

              // Use real wetted width for advection flux scaling (still divide by coarse cell area).
              Lw_flux = fmin(area, fmax(Lw_L, Lw_R));
            }
          }

          auto flux = cuHLLCRiemannSolverSWEs(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
          Scalar _h_flux = flux.h;
          Vector2 _hU_flux = (flux.q.x*normal + flux.q.y*shear);

          // adjustment of bed elevation at the face to avoid negative depth
          if (h_neib < h_small){
            delta_z = fmax(0.0, z_f - eta_this);
          }
          else{
            delta_z = fmax(0.0, fmin(dz_clip, z_f - eta_this));
          }
          z_f -= delta_z;
          Vector2 _z_flux = 0.5*g*(h_L + h_this)*(z_f - z_this)*normal;
          _h_advection += _h_flux*Lw_flux / volume;
          _hU_advection += (_hU_flux + _z_flux)*Lw_flux / volume;
        }
        h_advection[index] = _h_advection;    // store depth advection term
        hU_advection[index] = _hU_advection;  // store momentum advection term
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionMSWEsCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& z_gradient, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, SGS_Data sgs_data){

      auto mesh = h.mesh;

      cuAdvectionMSWEsCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        z_gradient.data.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_volumes.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr(),
        sgs_data);
    }

    __global__ void cuAdvectionNSWEsSRMCartesianKernel(Scalar* gravity, Scalar* centrifugal, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* z_gradient, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      const Scalar h_small = (Scalar)1.0e-10;
      Vector2 face_normal[4];
      Vector2 face_shear[4];
      face_normal[0] = Vector2(0.0, -1.0);
      face_normal[1] = Vector2(1.0, 0.0);
      face_normal[2] = Vector2(0.0, 1.0);
      face_normal[3] = Vector2(-1.0, 0.0);
      face_shear[0] = Vector2(1.0, 0.0);
      face_shear[1] = Vector2(0.0, 1.0);
      face_shear[2] = Vector2(-1.0, 0.0);
      face_shear[3] = Vector2(0.0, -1.0);
      while (index < phi_size){
        Scalar g_this = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Scalar centrifugal_this = centrifugal[index];
        Vector2 _z_gradient_this = z_gradient[index];
        Scalar eta_this = h_this + z_this;
        Vector2 hU_this = hU[index];
        Vector2 u_this = 0.0;
        if (h_this < h_small){
          u_this = 0.0;
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume = cell_volume[index];
        Scalar area = sqrt(volume);
        Scalar _h_advection(0.0);
        Scalar _h_advection_constraint(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          Vector2 normal = face_normal[i];
          Vector2 shear = face_shear[i];
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar g_neib = 0.0;
          Scalar h_neib = 0.0;
          Scalar z_neib = 0.0;
          Vector2 hU_neib = 0.0;
          Vector2 _z_gradient_neib = 0.0;
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            g_neib = gravity[id_neib];
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
            _z_gradient_neib = z_gradient[id_neib];
          }
          else{
            Flag id_boundary = neib.get_global_id();
            g_neib = g_this;
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            hU_neib = _hU_bound[id_boundary];
          }
          if (h_this < h_small && h_neib < h_small){
            continue;
          }
          Scalar eta_neib = z_neib + h_neib;
          Vector2 u_neib = 0.0;
          if (h_neib < h_small){
            u_neib = 0.0;
          }
          else{
            u_neib = hU_neib / h_neib;
          }
          Vector2 direction_this = 0.5*normal*area;
          Vector2 direction_neib = -0.5*normal*area;
          Scalar _z_this = z_this + dot(_z_gradient_this, direction_this);
          Scalar _z_neib = z_neib + dot(_z_gradient_neib, direction_neib);
          Scalar z_f = fmax(z_this, z_neib);
          Scalar delta_z = 0.0;
          Scalar dz_clip = _z_neib - _z_this;
          if (neib.is_boundary()){
            dz_clip = 0.0;
          }
          Scalar dz = z_neib - z_this - dz_clip;
          Scalar deta_this = fmax(0.0, fmin(dz, eta_neib - eta_this));
          Scalar deta_neib = fmax(0.0, fmin(-dz, -eta_neib + eta_this));
          Scalar eta_L = eta_this + deta_this;
          Scalar eta_R = eta_neib + deta_neib;
          Scalar h_L = fmax(0.0, eta_L - z_f);
          Scalar h_R = fmax(0.0, eta_R - z_f);
          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          Scalar g = 0.5*(g_this + g_neib);
          auto flux = cuHLLCRiemannSolverSWEs(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
          Scalar _h_flux = flux.h;
          Vector2 _hU_flux = (flux.q.x*normal + flux.q.y*shear);
          if (h_neib < h_small){
            delta_z = fmax(0.0, z_f - eta_this);
          }
          else{
            delta_z = fmax(0.0, fmin(dz_clip, z_f - eta_this));
          }
          z_f -= delta_z;
          Scalar eta_f = z_f + h_L;
          Vector2 _z_flux = -0.5*(g + centrifugal_this)*h_L*h_L*normal + (g_this + centrifugal_this)*h_this*eta_f*normal;
          _h_advection += _h_flux*area / volume;
          _hU_advection += (_hU_flux + _z_flux)*area / volume;
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionNSWEsSRMCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& centrifugal, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& z_gradient, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionNSWEsSRMCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(),
        centrifugal.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        z_gradient.data.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_volumes.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr());
    }
    __global__ void cuAdvectionNSWEs2ndCartesianKernel(Scalar* gravity, Scalar* _gravity_bound, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* u, Vector* _u_bound, Vector* h_gradient, Vector* eta_gradient, Tensor* u_gradient, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      while (index < phi_size){
        Scalar g_this = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Scalar eta_this = h_this + z_this;
        Vector2 u_this = u[index];
        Vector2 grad_h_this = h_gradient[index];
        Vector2 grad_eta_this = eta_gradient[index];
        Tensor2 grad_u_this = u_gradient[index];
        Scalar volume_this = cell_volume[index];
        Scalar area = sqrt(volume_this);
        Scalar cell_size = sqrt(volume_this);
        Vector2 face_normal[4];
        face_normal[0] = Vector2(0.0, -1.0);
        face_normal[1] = Vector2(1.0, 0.0);
        face_normal[2] = Vector2(0.0, 1.0);
        face_normal[3] = Vector2(-1.0, 0.0);
        Scalar _h_advection(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          Vector2 normal = face_normal[i];
          Vector2 shear = uni(perpend(normal));
          Vector2 direction_this = 0.5*normal*cell_size;
          Scalar _h_this = h_this + dot(grad_h_this, direction_this);
          Scalar _eta_this = eta_this + dot(grad_eta_this, direction_this);
          Scalar _z_this = _eta_this - _h_this;
          Vector2 _u_this = u_this + dot(grad_u_this, direction_this);
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            Scalar g_neib = gravity[id_neib];
            Scalar h_neib = h[id_neib];
            Scalar z_neib = z[id_neib];
            Scalar eta_neib = h_neib + z_neib;
            Vector2 u_neib = u[id_neib];
            Vector2 grad_h_neib = h_gradient[id_neib];
            Vector2 grad_eta_neib = eta_gradient[id_neib];
            Tensor2 grad_u_neib = u_gradient[id_neib];
            Vector2 direction_neib = -0.5*normal*cell_size;
            Scalar _h_neib = h_neib + dot(grad_h_neib, direction_neib);
            Scalar _eta_neib = eta_neib + dot(grad_eta_neib, direction_neib);
            Scalar _z_neib = _eta_neib - _h_neib;
            Vector2 _u_neib = u_neib + dot(grad_u_neib, direction_neib);
            Scalar grav = (g_this + g_neib) / 2.0;
            Scalar z_face = fmax(_z_this, _z_neib);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(_h_neib + _z_neib - z_face, 0.0);
            Vector2 u_L(dot(_u_this, normal), dot(_u_this, shear));
            Vector2 u_R(dot(_u_neib, normal), dot(_u_neib, shear));
            auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
            Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
            Vector2 _z_flux = -0.5*grav*h_L*h_L*normal + 0.5*g_this*(_eta_this - z_this)*(_eta_this - z_this)*normal;
            _h_advection += flux.h*area / volume_this;
            _hU_advection += (_hU_flux + _z_flux)*area / volume_this;
          }
          else{
            Flag id_boundary = neib.get_global_id();
            Scalar g_bound = _gravity_bound[id_boundary];
            Scalar h_bound = _h_bound[id_boundary];
            Scalar z_bound = _z_bound[id_boundary];
            Scalar grav = (g_this + g_bound) / 2.0;
            Scalar z_face = fmax(_z_this, z_bound);
            Scalar h_L = fmax(_h_this + _z_this - z_face, 0.0);
            Scalar h_R = fmax(h_bound + z_bound - z_face, 0.0);
            Vector2 u_bound = _u_bound[id_boundary];
            Vector2 u_L(dot(_u_this, normal), dot(_u_this, shear));
            Vector2 u_R(dot(u_bound, normal), dot(u_bound, shear));
            auto flux = cuHLLCRiemannSolverSWEs(grav, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
            Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
            Vector2 _z_flux = -0.5*grav*h_L*h_L*normal + 0.5*g_this*(_eta_this - z_this)*(_eta_this - z_this)*normal;
            _h_advection += flux.h*area / volume_this;
            _hU_advection += (_hU_flux + _z_flux)*area / volume_this;
          }
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        index += blockDim.x * gridDim.x;
      }
    }

    __global__ void cuAdvectionNSWEsOrderReducerSimCartesianKernel(Scalar* h, Vector* h_gradient, Vector* eta_gradient, Tensor2* u_gradient, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      const Scalar h_small = (Scalar)1.0e-10;
      Scalar eps = 0.05;
      Scalar h_tres = 1e-3;
      Scalar h_neibs[4];
      while (index < phi_size){
        Scalar h_this = h[index];
        if (h_this <= h_small){
          h_gradient[index] = 0.0;
          eta_gradient[index] = 0.0;
          u_gradient[index] = 0.0;
        }
        else{
          for (Flag i = 0; i < 4; ++i){
            ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
            if (!neib.is_boundary()){
              Flag id_neib = neib.get_global_id();
              Scalar h_neib = h[id_neib];
              h_neibs[i] = h_neib;
              if (h_neib <= eps*h_this && h_neib > h_small){
                h_gradient[index] = 0.0;
                eta_gradient[index] = 0.0;
                u_gradient[index] = 0.0;
                h_gradient[id_neib] = 0.0;
                eta_gradient[id_neib] = 0.0;
                u_gradient[id_neib] = 0.0;
              }
            }
          }
          if ((h_neibs[0] <= h_small && h_neibs[2] <= h_small) || (h_neibs[1] <= h_small && h_neibs[3] <= h_small)){
            h_gradient[index] = 0.0;
            eta_gradient[index] = 0.0;
            u_gradient[index] = 0.0;
          }
        }
        index += blockDim.x * gridDim.x;
      }
    }

    void cuAdvectionNSWEs2ndCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& hU_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionNSWEs2ndCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(), 
      gravity.boundary_value.dev_ptr(), 
      h.data.dev_ptr(), 
      h.boundary_value.dev_ptr(), 
      z.data.dev_ptr(), 
      z.boundary_value.dev_ptr(), 
      hU.data.dev_ptr(), 
      hU.boundary_value.dev_ptr(), 
      h_gradient.data.dev_ptr(), 
      eta_gradient.data.dev_ptr(), 
      hU_gradient.data.dev_ptr(), 
      h.data.size(), 
      mesh->cell_neighbours.dev_ptr(), 
      mesh->cell_neighbours.length(), 
      mesh->cell_volumes.dev_ptr(), 
      h_advection.data.dev_ptr(), 
      hU_advection.data.dev_ptr());

    }

    __global__ void cuAdvectionSWEsGeorgeCartesianKernel(Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
      const Scalar h_small = (Scalar)1.0e-10;
      Vector2 face_normal[4];
      Vector2 face_shear[4];
      face_normal[0] = Vector2(0.0, -1.0);
      face_normal[1] = Vector2(1.0, 0.0);
      face_normal[2] = Vector2(0.0, 1.0);
      face_normal[3] = Vector2(-1.0, 0.0);
      face_shear[0] = Vector2(1.0, 0.0);
      face_shear[1] = Vector2(0.0, 1.0);
      face_shear[2] = Vector2(-1.0, 0.0);
      face_shear[3] = Vector2(0.0, -1.0);
      while (index < phi_size){
        Scalar g_this = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Vector2 hU_this = hU[index];
        Vector2 u_this = 0.0;
        if (h_this < h_small){
          u_this = 0.0;
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume = cell_volume[index];
        Scalar area = sqrt(volume);
        Scalar _h_advection(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          Vector2 normal = face_normal[i];
          Vector2 shear = face_shear[i];
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar g_neib = 0.0;
          Scalar h_neib = 0.0;
          Scalar z_neib = 0.0;
          Vector2 hU_neib = 0.0;
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            g_neib = gravity[id_neib];
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
          }
          else{
            Flag id_boundary = neib.get_global_id();
            g_neib = g_this;
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            hU_neib = _hU_bound[id_boundary];
          }
          if (h_this < h_small && h_neib < h_small){
            continue;
          }
          Vector2 u_neib = 0.0;
          if (h_neib < h_small){
            u_neib = 0.0;
          }
          else{
            u_neib = hU_neib / h_neib;
          }
          Scalar h_L = h_this;
          Scalar h_R = h_neib;
          Scalar z_L = z_this;
          Scalar z_R = z_neib;
          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          Scalar g = 0.5*(g_this + g_neib);
          auto flux = cuGeorgeRiemannSolverSWEs(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R), ScalarRiemannState(z_L, z_R));
          Scalar _h_flux = flux.h;
          Vector2 _hU_flux = (flux.q.x*normal + flux.q.y*shear);
          _h_advection += _h_flux*area / volume;
          _hU_advection += _hU_flux*area / volume;
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }


    void cuAdvectionSWEsGeorgeCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection){

      auto mesh = h.mesh;

      cuAdvectionSWEsGeorgeCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_volumes.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr());
    }

__global__ void cuAdvectionSWEsRFGeorgeCartesianKernel(Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection, Vector* hU_EW, Vector* hU_NS){

      unsigned int index = blockDim.x * blockIdx.x + threadIdx.x;
  const Scalar h_small = (Scalar)1.0e-10;
      Vector2 face_normal[4];
      Vector2 face_shear[4];
      face_normal[0] = Vector2(0.0, -1.0);
      face_normal[1] = Vector2(1.0, 0.0);
      face_normal[2] = Vector2(0.0, 1.0);
      face_normal[3] = Vector2(-1.0, 0.0);
      face_shear[0] = Vector2(1.0, 0.0);
      face_shear[1] = Vector2(0.0, 1.0);
      face_shear[2] = Vector2(-1.0, 0.0);
      face_shear[3] = Vector2(0.0, -1.0);
      while (index < phi_size){
        Scalar g_this = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Vector2 hU_this = hU[index];
        Vector2 u_this = 0.0;
        if (h_this < h_small){
          u_this = 0.0;
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume = cell_volume[index];
        Scalar area = sqrt(volume);
        Scalar _h_advection(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          Vector2 normal = face_normal[i];
          Vector2 shear = face_shear[i];
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar g_neib = 0.0;
          Scalar h_neib = 0.0;
          Scalar z_neib = 0.0;
          Vector2 hU_neib = 0.0;
          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            g_neib = gravity[id_neib];
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
          }
          else{
            Flag id_boundary = neib.get_global_id();
            g_neib = g_this;
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            hU_neib = _hU_bound[id_boundary];
          }
          if (h_this < h_small && h_neib < h_small){
            continue;
          }
          Vector2 u_neib = 0.0;
          if (h_neib < h_small){
            u_neib = 0.0;
          }
          else{
            u_neib = hU_neib / h_neib;
          }
          Scalar h_L = h_this;
          Scalar h_R = h_neib;
          Scalar z_L = z_this;
          Scalar z_R = z_neib;
          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          Scalar g = 0.5*(g_this + g_neib);
          auto flux = cuGeorgeRiemannSolverSWEs(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R), ScalarRiemannState(z_L, z_R));
          Scalar _h_flux = flux.h;
          Vector2 _hU_flux = (flux.q.x*normal + flux.q.y*shear);
          if(i == 0){
            hU_NS[index].y = flux.h;
          }
          if(i == 2){
            hU_NS[index].x = flux.h;
          }
          if(i == 1){
            hU_EW[index].x = flux.h;
          }
          if(i == 3){
            hU_EW[index].y = flux.h;
          }
          _h_advection += _h_flux*area / volume;
          _hU_advection += _hU_flux*area / volume;
        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        __syncthreads();
        index += blockDim.x * gridDim.x;
      }
    }


    void cuAdvectionSWEsRFGeorgeCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, cuFvMappedField<Vector, on_cell>& hU_EW, cuFvMappedField<Vector, on_cell>& hU_NS){

      auto mesh = h.mesh;

      cuAdvectionSWEsRFGeorgeCartesianKernel << <BLOCKS_PER_GRID, THREADS_PER_BLOCK >> >(gravity.data.dev_ptr(),
        h.data.dev_ptr(),
        h.boundary_value.dev_ptr(),
        z.data.dev_ptr(),
        z.boundary_value.dev_ptr(),
        hU.data.dev_ptr(),
        hU.boundary_value.dev_ptr(),
        h.data.size(),
        mesh->cell_neighbours.dev_ptr(),
        mesh->cell_neighbours.length(),
        mesh->cell_volumes.dev_ptr(),
        h_advection.data.dev_ptr(),
        hU_advection.data.dev_ptr(),
        hU_EW.data.dev_ptr(),
        hU_NS.data.dev_ptr());
    }

  }//end of namespace fv--------


}//--end of namespace GC--------

