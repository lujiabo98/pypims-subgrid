// ======================================================================================
// Name                :    GeoClasses : Generic Geophysical Flow Modelling Framework
// Description         :    This code pack provides a generic framework for developing 
//                          Geophysical CFD software.
// ======================================================================================
// Version             :    0.1 
// Author              :    Xilin Xia (PhD candidate in Newcastle University)
// Create Time         :    2014/10/04
// Update Time         :    2015/10/15
// ======================================================================================
// Copyright @ Xilin Xia 2015 . All rights reserved.
// ======================================================================================

/*!
  \flie cuda_advection_NSWEs.h
  \brief Header file for advection of non hydrostatic shallow water equations

  \version 0.1
  \author xilin xia
*/

#ifndef CUDA_ADVECTION_NSWES_H
#define CUDA_ADVECTION_NSWES_H

#include "cuda_mapped_field.h"
#include "Scalar.h"
#include "Vector.h"
#include "Tensor.h"
#include "Flag.h"
#include "sgs_numerics.h"


namespace GC{

  using SGS_Data=SGSView<cudaTextureObject_t>;
#ifdef __CUDACC__
  struct CudaSGSLookup {
    __device__ float operator()(cudaTextureObject_t t,float x,float y) const {return tex2D<float>(t,x,y);}
  };
  __device__ inline Vector sgs_received_momentum(Vector f,Vector b,Scalar w){return Vector(sgs::mul_rn(sgs::add_rn(f.x,b.x),w),sgs::mul_rn(sgs::add_rn(f.y,b.y),w));}
  __device__ inline void sgs_receive_face(SGS_Data s,unsigned j,Scalar q,Scalar fx,Scalar fy,Scalar w){sgs::receive(s,j,q,fx,fy,w);}
  __device__ inline Scalar sgs_eta_from_volume(const SGS_Data& s,unsigned id,Scalar v){return sgs::eta(s,id,v,CudaSGSLookup{});}
  __device__ inline Scalar sgs_wet_area(const SGS_Data& s,unsigned id,Scalar e){return sgs::wet_area(s,id,e,CudaSGSLookup{});}
#endif
  namespace fv{

    void cuAdvectionNSWEs2nd(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    void cuAdvectionNSWEs2ndRobust(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    void cuAdvectionNSWEs2ndCurv(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& centrifugal, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    ///This function is an implementation which avoids accumulating velocity
    void cuAdvectionNSWEs2ndRobustCurv(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& centrifugal, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    ///This function is faster, but it takes two more arguments
    void cuAdvectionNSWEs2ndFast(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& u, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& u_gradient, cuFvMappedField<Scalar, on_halffacet>& h_flux, cuFvMappedField<Vector, on_halffacet>& hU_flux, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    ///Calculating advaction based on a modified SWEs, e.g. Berthon (2012) Efficient well-balanced hydrostatic upwind schemes for shallow-water equations
    void cuAdvectionMSWEs(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, cuFvMappedField<Scalar, on_cell>& dt_mass);
  
    ///A fast 1st order hydrostatic reconstruction method for SWEs on Cartesian grids only 
    void cuAdvectionSWEsCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, SGS_Data sgs_data = {false});
    // Identical numerical stages with communication permitted between them.
    // 数值计算阶段保持一致，允许在阶段之间交换分区信息。
    void cuAdvectionSWEsCartesianRaw(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& dh, cuFvMappedField<Vector, on_cell>& dq, SGS_Data s);
    void cuSGSDrainingFactors(cuFvMappedField<Scalar, on_cell>& h, SGS_Data s);
    void cuSGSApplyDraining(cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& dh, cuFvMappedField<Vector, on_cell>& dq, SGS_Data s);
    
    ///A fast 1st order hydrostatic reconstruction method for SWEs on Cartesian grids only Recording mass flux
    void cuAdvectionSWEsRFCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, cuFvMappedField<Vector, on_cell>& hU_EW, cuFvMappedField<Vector, on_cell>& hU_NS);

    ///A fast 1st order hydrostatic reconstruction method for SWEs on Cartesian grids only Asymptotic Preserving    
    void cuAdvectionSWEsAPCartesian(cuFvMappedField<Scalar, on_cell>& manning, cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    ///A fast 1st order surface reconstruction method for SWEs on Cartesian grids only 
    void cuAdvectionMSWEsCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& z_gradient, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, SGS_Data sgs_data = {false});
    
    ///A fast 1st order surface reconstruction method for non-hydrostatic SWEs on Cartesian grids only
    void cuAdvectionNSWEsSRMCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& centrifugal, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& z_gradient, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    ///A fast 2nd order hydrostatic reconstruction method for SWEs on Cartesian grids only 
    void cuAdvectionNSWEs2ndCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Vector, on_cell>& h_gradient, cuFvMappedField<Vector, on_cell>& eta_gradient, cuFvMappedField<Tensor, on_cell>& hU_gradient, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);

    ///D. L. George's Riemann solver with source terms on Cartesian grids only
    void cuAdvectionSWEsGeorgeCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection);
    
    ///D. L. George's Riemann solver with source terms on Cartesian grids only Recording mass flux
    void cuAdvectionSWEsRFGeorgeCartesian(cuFvMappedField<Scalar, on_cell>& gravity, cuFvMappedField<Scalar, on_cell>& h, cuFvMappedField<Scalar, on_cell>& z, cuFvMappedField<Vector, on_cell>& hU, cuFvMappedField<Scalar, on_cell>& h_advection, cuFvMappedField<Vector, on_cell>& hU_advection, cuFvMappedField<Vector, on_cell>& hU_EW, cuFvMappedField<Vector, on_cell>& hU_NS);

  }//end of namespace fv---------------


}//--end of namespace GC---------------


#endif
