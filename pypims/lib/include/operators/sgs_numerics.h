#pragma once
#include "sgs_view.h"
#include "mesh_fv_entities.h"
#include "riemann.h"
#include <cmath>
#if !defined(__CUDA_ARCH__)
#include "cpu_norm.h"
#include "cpu_power.h"
#endif
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA && !defined(__CUDA_ARCH__)
#include "cpu_math_oracle.h"
#endif
// v9 formulas shared by host and device; backend loops and storage are separate.
// 主机与设备共用 v9 公式，循环调度和存储单独实现。
namespace GC { namespace sgs {
using namespace GC::fv;
// Preserve device fusion before the final binary32 table coordinate/area cast.
// 在最终转换为 binary32 查表坐标或面积前，保持设备端融合运算的舍入。
HEMI_DEV_CALLABLE_INLINE float fused_geometry_coordinate(Scalar ratio,int levels){
#ifdef __CUDA_ARCH__
    return ratio*(levels-1)+0.5f;
#else
    return static_cast<float>(std::fma(ratio,Scalar(levels-1),Scalar(0.5)));
#endif
}
HEMI_DEV_CALLABLE_INLINE float fused_geometry_area(Scalar eta,float zmax,float area,float width){
#ifdef __CUDA_ARCH__
    return area+(eta-zmax)*width;
#else
    return static_cast<float>(std::fma(eta-zmax,Scalar(width),Scalar(area)));
#endif
}

template<class S,class Lookup>
  HEMI_DEV_CALLABLE_INLINE Scalar eta(const S& s, unsigned int id, Scalar vol,const Lookup& lookup){
    Scalar zmin=s.d_cell_min_z[id], zmax=s.d_cell_max_z[id];
    Scalar vmax=s.d_cell_max_vol[id], valid_area=s.d_cell_max_aw[id];
    if(vol<=0.0)return zmin;
    if(vmax<=1e-10)return zmin+vol/valid_area;
    if(vol>=vmax)return zmax+(vol-vmax)/valid_area;
#ifdef __CUDA_ARCH__
    float u=(vol/vmax)*(s.num_levels-1)+0.5f;
#else
    float u=fused_geometry_coordinate(vol/vmax,s.num_levels);
#endif
    return lookup(s.tex_z_from_vol,u,id+0.5f);
  }
template<class S,class Lookup>
  HEMI_DEV_CALLABLE_INLINE Scalar wet_area(const S& s,unsigned int id,Scalar eta,const Lookup& lookup){
    Scalar zmin=s.d_cell_min_z[id],zmax=s.d_cell_max_z[id];
    if(eta<zmin)return 0.0;
    if(eta>=zmax)return s.d_cell_max_aw[id];
#ifdef __CUDA_ARCH__
    float u=(eta-zmin)/(zmax-zmin)*(s.num_levels-1)+0.5f;
#else
    float u=fused_geometry_coordinate((eta-zmin)/(zmax-zmin),s.num_levels);
#endif
    return lookup(s.tex_cell_aw,u,id+0.5f);
  }

// Separate rounding is part of the accepted shared-face arithmetic.
// 分别舍入属于已验收共享面算术的一部分。
HEMI_DEV_CALLABLE_INLINE Scalar add_rn(Scalar a,Scalar b) {
#ifdef __CUDA_ARCH__
 return __dadd_rn(a,b);
#else
 volatile Scalar v=a+b;return v;
#endif
}
HEMI_DEV_CALLABLE_INLINE Scalar mul_rn(Scalar a,Scalar b) {
#ifdef __CUDA_ARCH__
 return __dmul_rn(a,b);
#else
 volatile Scalar v=a*b;return v;
#endif
}
template<class S> HEMI_DEV_CALLABLE_INLINE void receive(S s,unsigned j,Scalar q,Scalar fx,Scalar fy,Scalar w) {
 s.audit_face_flux[j]=-q;s.riemann_face_momentum[j]=Vector(-fx,-fy);s.face_wet_width[j]=w;
 Vector f=s.riemann_face_momentum[j],b=s.bed_face_momentum[j];
 s.balanced_face_momentum[j]=Vector(mul_rn(add_rn(f.x,b.x),w),mul_rn(add_rn(f.y,b.y),w));
 if(s.audit_local_faces){s.audit_local_faces[24*j+6]=w;s.audit_local_faces[24*j+9]=-q;
  s.audit_local_faces[24*j+10]=-q;s.audit_local_faces[24*j+12]=-fx*w;s.audit_local_faces[24*j+13]=-fy*w;}
}
    HEMI_DEV_CALLABLE_INLINE RiemannFluxSWEs hllc(const Scalar& g, const ScalarRiemannState& h,const VectorRiemannState& q){
      Scalar h_L = h.L;
      Scalar h_R = h.R;
      Scalar qx_L = q.L.x;
      Scalar qy_L = q.L.y;
      Scalar qx_R = q.R.x;
      Scalar qy_R = q.R.y;
      Scalar u_L, u_R, v_L, v_R;
      Scalar h_small = 1.0e-10;

      if(h_L <= h_small && h_R <= h_small){
        return RiemannFluxSWEs(0.0, Vector2(0.0, 0.0));
      }
      
      if(h_L <= h_small){
        u_L = 0.0;
        v_L = 0.0;
      }else{
        u_L = qx_L/h_L;
        v_L = qy_L/h_L;
      }

      if(h_R <= h_small){
        u_R = 0.0;
        v_R = 0.0;
      }else{
        u_R = qx_R/h_R;
        v_R = qy_R/h_R;
      }
      
      Scalar a_L = sqrt(g*h_L);
      Scalar a_R = sqrt(g*h_R);
      
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA && !defined(__CUDA_ARCH__)
      Scalar wave_base=(a_L+a_R)/2.0+(u_L-u_R)/4.0;
      Scalar h_star=sgcpu::math_audit::sample(0,wave_base,2.0,GC::cpu_math::square_compatible(wave_base))/g;
#elif !defined(__CUDA_ARCH__)
      Scalar h_star = GC::cpu_math::square_compatible((a_L+a_R)/2.0+(u_L-u_R)/4.0)/g;
#else
      Scalar h_star = pow((a_L + a_R)/2.0 + (u_L - u_R)/4.0, 2.0)/g;
#endif
      Scalar u_star = (u_L + u_R)/2.0 + a_L - a_R;
      Scalar a_star = sqrt(g*h_star);

      Scalar s_L, s_R;
      if(h_L <= h_small){
        s_L = u_R - 2.0*a_R;
      }else{
        s_L = fmin(u_L - a_L, u_star - a_star);
      }
      
      if(h_R <= h_small){
        s_R = u_L + 2.0*a_L;
      }else{
        s_R = fmax(u_R + a_R, u_star + a_star);
      }

      Scalar s_M = (s_L*h_R*(u_R - s_R) - s_R*h_L*(u_L - s_L))/(h_R*(u_R - s_R) - h_L*(u_L - s_L));
    
      Scalar h_flux_L = qx_L;
#ifdef __CUDA_ARCH__
      Scalar qx_flux_L = u_L*qx_L + 0.5*g*h_L*h_L;
#else
      // Match actual production face buffers and their independent rounding oracle.
      // 与生产内核实际面缓冲及独立舍入参照一致；波速数学函数另行核对。
      Scalar qx_flux_L = std::fma(0.5*g*h_L,h_L,u_L*qx_L);
#endif
      Scalar qy_flux_L = u_L*qy_L;

      Scalar h_flux_R = qx_R;
#ifdef __CUDA_ARCH__
      Scalar qx_flux_R = u_R*qx_R + 0.5*g*h_R*h_R;
#else
      Scalar qx_flux_R = std::fma(0.5*g*h_R,h_R,u_R*qx_R);
#endif
      Scalar qy_flux_R = u_R*qy_R;

#ifdef __CUDA_ARCH__
      Scalar h_flux_M = (s_R*h_flux_L - s_L*h_flux_R + s_L*s_R*(h_R - h_L))/(s_R - s_L);
      Scalar qx_flux_M = (s_R*qx_flux_L - s_L*qx_flux_R + s_L*s_R*(qx_R - qx_L))/(s_R - s_L);
#else
      Scalar h_flux_M = std::fma(s_L*s_R,h_R-h_L,std::fma(s_R,h_flux_L,-s_L*h_flux_R))/(s_R-s_L);
      Scalar qx_flux_M = std::fma(s_L*s_R,qx_R-qx_L,std::fma(s_R,qx_flux_L,-s_L*qx_flux_R))/(s_R-s_L);
#endif

      Scalar h_flux, qx_flux, qy_flux;
      if(0.0 <= s_L){
        h_flux = h_flux_L;
        qx_flux = qx_flux_L;
        qy_flux = qy_flux_L;
      }else if(s_L <= 0.0 && 0.0 <= s_M){
        h_flux = h_flux_M;
        qx_flux = qx_flux_M;
        qy_flux = h_flux_M*v_L; 
      }else if(s_M <= 0.0 && 0.0 <= s_R){
        h_flux = h_flux_M;
        qx_flux = qx_flux_M;
        qy_flux = h_flux_M*v_R; 
      }else{
        h_flux = h_flux_R;
        qx_flux = qx_flux_R;
        qy_flux = qy_flux_R;
      }
      return RiemannFluxSWEs(h_flux, Vector2(qx_flux, qy_flux));
    }
template<class S,class Lookup>
HEMI_DEV_CALLABLE_INLINE void cartesian_cell(unsigned index,Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Vector* cell_centres, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection, S sgs_data, ShortTripleFlag* h_type, ShortTripleFlag* hu_type,const Lookup& lookup){
      Scalar h_small = 1.0e-10;
      Scalar vol_small = 1.0e-6; // m^3, SGS cell volume threshold for dry/wet
      Scalar eps = 1.0e-32;
      Vector2 face_normal[4];
      face_normal[0] = Vector2(0.0, -1.0);
      face_normal[1] = Vector2(1.0, 0.0);
      face_normal[2] = Vector2(0.0, 1.0);
      face_normal[3] = Vector2(-1.0, 0.0);
      
        Scalar g = gravity[index];
        Scalar h_this = h[index];
        Scalar z_this = z[index];
        Vector2 hU_this = hU[index];
        Scalar eta_this = {};
        Scalar vol = h_this * cell_volume[index];
        eta_this = sgs_data.use_sgs ? sgs::eta(sgs_data,index,vol,lookup) : h_this+z_this;

        Vector2 u_this = {};
        
        if (vol < vol_small){
          u_this = {};
        }
        else{
          u_this = hU_this / h_this;
        }
        Scalar volume = cell_volume[index];  // cell area in 2D
        Scalar area = sqrt(volume);  // face length in 2D
        Scalar _h_advection(0.0);
        Vector2 _hU_advection(0.0, 0.0);
        for (Flag i = 0; i < 4; ++i){
          if (sgs_data.audit_face_flux) sgs_data.audit_face_flux[4*index+i] = {};
          Scalar* diagnostic=sgs_data.audit_local_faces?sgs_data.audit_local_faces+24*(4*index+i):nullptr;
          if(diagnostic){for(int k=0;k<24;++k)diagnostic[k]=0;diagnostic[11]=1;}
          if (sgs_data.balanced_face_momentum) sgs_data.balanced_face_momentum[4*index+i] = Vector(0.0);
          if (sgs_data.riemann_face_momentum) {
            sgs_data.riemann_face_momentum[4*index+i]=Vector(0.0);
            sgs_data.bed_face_momentum[4*index+i]=Vector(0.0);
            sgs_data.face_wet_width[4*index+i]=0.0;
          }
          ShortDualHandle neib = cell_neigbours[i*cell_neighbours_length + index];
          Scalar h_neib = {};
          Scalar z_neib = {};
          Vector2 hU_neib(0.0, 0.0);
          Scalar eta_neib = {};
          bool prescribed_discharge=false;
          bool rigid_boundary=false;
          Flag boundary_h_primary=0;

          if (!neib.is_boundary()){
            Flag id_neib = neib.get_global_id();
            h_neib = h[id_neib];
            z_neib = z[id_neib];
            hU_neib = hU[id_neib];
            
            eta_neib = sgs_data.use_sgs ? sgs::eta(sgs_data,id_neib,h_neib*cell_volume[id_neib],lookup) : h_neib+z_neib;
          }
          else{   // Boundary
            Flag id_boundary = neib.get_global_id();
            h_neib = _h_bound[id_boundary];
            z_neib = _z_bound[id_boundary];
            hU_neib = _hU_bound[id_boundary];
            boundary_h_primary=h_type[id_boundary].getx();
            auto hu_code=hu_type[id_boundary];
            prescribed_discharge=(boundary_h_primary==2 && hu_code.getx()==3);
            rigid_boundary=(hu_code.getx()==2 && (hu_code.gety()==2 || hu_code.gety()==3));
            // Boundary ids index boundary arrays, not cell arrays; do not index SGS cell tables with boundary ids.
            eta_neib = h_neib + z_neib;

          }
          
          if ((h_this == 0.0) && (h_neib == 0.0) && !prescribed_discharge){
            continue;
          }

          Vector2 normal = face_normal[i];
          Vector2 shear = uni(perpend(normal));
          Vector2 u_neib = {};
          
          if (h_neib * cell_volume[index] < vol_small){
            u_neib = {};
          }
          else{
            u_neib = hU_neib / h_neib;
          }
          Vector2 u_L(dot(u_this, normal), dot(u_this, shear));
          Vector2 u_R(dot(u_neib, normal), dot(u_neib, shear));
          Scalar z_f = fmax(z_this, z_neib);

          // Default: coarse-grid face length.
          Scalar Lw_star = area;  // min(Lw_L, Lw_R)

          // SGS Face Lookup
          float face_min_z = z_f;
          float face_max_z = z_f;
          float face_max_area = 0.0f;
          float face_max_width = 0.0f;
          typename S::texture_type tex_area = {};
          typename S::texture_type tex_width = {};
          int row_idx = -1;
          bool valid_face = false;

          if (sgs_data.use_sgs) {
              row_idx = index;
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

              z_f = face_min_z;

              if (neib.is_boundary()) {
                  // Extrapolated h is an equivalent depth; fixed h retains the
                  // public boundary-depth datum z_boundary+h_boundary.
                  // 外推 h 为等效水深；固定 h 保留公开边界水深语义，即水位为 z_boundary+h_boundary。
                  if(boundary_h_primary==2)
                      eta_neib=sgs::eta(sgs_data,index,h_neib*volume,lookup);
                  else if(h_neib<=0.0 && norm(hU_neib)<=1e-12)
                      eta_neib=face_min_z; // explicitly dry fall boundary
                  if(prescribed_discharge && dot(hU_neib,normal)<0.0 && eta_neib<=face_min_z) {
                      Scalar qn=dot(hU_neib,normal);
                      eta_neib=face_min_z+cbrt(qn*qn/g); // dry-start critical-depth estimate
                  }
              }

              if ((eta_this <= face_min_z) && (eta_neib <= face_min_z) &&
                  !(prescribed_discharge && dot(hU_neib,normal)<0.0 && face_max_width>0.0)) {
                  // Both sides dry at SGS face
                  continue;
              }
          }

          // Use SGS face wetted-area curve to build an effective depth for the Riemann problem.
          // This prevents unrealistically large wave speeds/pressures that can arise if we use
          // z_f=face_min_z (deep subgrid channel) directly as the bed in the Riemann solver
          // and then scale fluxes again by wetted area.
          Scalar h_L = {};
          Scalar h_R = {};
          Scalar diagnostic_width_L=0,diagnostic_width_R=0;
          if (valid_face) {
            float area_L = 0.0f;
            float area_R = 0.0f;

            float width_L = 0.0f;
            float width_R = 0.0f;

            if (eta_this >= face_max_z) {
              width_L = face_max_width;
#ifdef __CUDA_ARCH__
              area_L = face_max_area + (eta_this - face_max_z) * face_max_width;
#else
              area_L = fused_geometry_area(eta_this,face_max_z,face_max_area,face_max_width);
#endif
            } else if (eta_this <= face_min_z) {
              area_L = 0.0f;
              width_L = 0.0f;
            } else {
#ifdef __CUDA_ARCH__
              float u_tex_L = (eta_this - face_min_z) / (face_max_z - face_min_z) * (sgs_data.num_levels - 1) + 0.5f;
#else
              float u_tex_L = fused_geometry_coordinate((eta_this-face_min_z)/(face_max_z-face_min_z),sgs_data.num_levels);
#endif
              area_L = lookup(tex_area, u_tex_L, row_idx + 0.5f);
              width_L = lookup(tex_width, u_tex_L, row_idx + 0.5f);
            }

            if (eta_neib >= face_max_z) {
              width_R = face_max_width;
#ifdef __CUDA_ARCH__
              area_R = face_max_area + (eta_neib - face_max_z) * face_max_width;
#else
              area_R = fused_geometry_area(eta_neib,face_max_z,face_max_area,face_max_width);
#endif
            } else if (eta_neib <= face_min_z) {
              area_R = 0.0f;
              width_R = 0.0f;
            } else {
#ifdef __CUDA_ARCH__
              float u_tex_R = (eta_neib - face_min_z) / (face_max_z - face_min_z) * (sgs_data.num_levels - 1) + 0.5f;
#else
              float u_tex_R = fused_geometry_coordinate((eta_neib-face_min_z)/(face_max_z-face_min_z),sgs_data.num_levels);
#endif
              area_R = lookup(tex_area, u_tex_R, row_idx + 0.5f);
              width_R = lookup(tex_width, u_tex_R, row_idx + 0.5f);
            }

            // Both states of one Riemann problem must use ONE face width.
            // A(eta)/W(eta) can decrease when a bench first wets. Using a
            // different denominator on each side then reverses the pressure
            // head even though A(eta) and eta are strictly increasing.
            // The union wet width keeps A_L/Wstar and A_R/Wstar monotone in
            // the two elevations and does not exceed either local wave depth.
            // 同一 Riemann 问题两侧必须使用同一个湿宽。台阶初湿时 A/W 可下降，
            // 两侧各用自身湿宽会反转压力水头。共同湿宽使两侧重构水深随水位单调变化。
            Lw_star=fmax(width_L,width_R);
            diagnostic_width_L=width_L;diagnostic_width_R=width_R;
            h_L=(Lw_star>0.0)?area_L/Lw_star:0.0;
            h_R=(Lw_star>0.0)?area_R/Lw_star:0.0;
            
            if (prescribed_discharge) {
                // IO stores Q divided by the nominal boundary length. Convert
                // to velocity using the same wet area used by the face flux.
                // IO 保存 Q/名义边长；速度换算必须使用面通量采用的同一过水面积。
                Lw_star=fmax(width_L,width_R);
                if(area_R>0.0)u_R.x=dot(hU_neib,normal)*area/area_R;
                if(Lw_star<=0.0 && dot(hU_neib,normal)<0.0 && face_max_width>0.0) {
                    // A prescribed incoming volume cannot disappear because
                    // the current wet-width lookup returns zero at a dry face.
                    // Initialize a critical inflow state on the valid face;
                    // the imposed Neumann mass flux below remains exact.
                    // 干面查表湿宽为零不能丢失规定入流。用有效面上的临界入流状态初始化，
                    // 下方直接施加的 Neumann 质量通量仍保持精确。
                    Lw_star=face_max_width;
                    Scalar q_per_wet_width=dot(hU_neib,normal)*area/Lw_star;
                    h_L=0.0;h_R=cbrt(q_per_wet_width*q_per_wet_width/g);
                    u_R.x=q_per_wet_width/h_R;
                }
            }
          } else {
            // Fallback to standard Cartesian SWEs reconstruction
            h_L = fmax(0.0, eta_this - z_f);
            h_R = fmax(0.0, eta_neib - z_f);
          }

          auto flux = sgs::hllc(g, ScalarRiemannState(h_L, h_R), VectorRiemannState(h_L*u_L, h_R*u_R));
          Vector2 _hU_flux = flux.q.x*normal + flux.q.y*shear;
          Vector2 _z_flux = -0.5*g*h_L*h_L*normal;
          Scalar _h_flux = flux.h;
          if (sgs_data.use_sgs && rigid_boundary) _h_flux=0.0;
          if (sgs_data.use_sgs && prescribed_discharge && Lw_star>0.0) {
              _h_flux=dot(hU_neib,normal)*area/Lw_star;
              Vector2 incoming=(_h_flux<0.0)?u_R:u_L;
              // Neumann discharge: prescribed volume and consistent advective
              // momentum; interior hydrostatic pressure balances the bed term.
              // Neumann 条件保留规定水量及相容平流动量；内部静水压力与床面项平衡。
              _hU_flux=_h_flux*(incoming.x*normal+incoming.y*shear)+0.5*g*h_L*h_L*normal;
          }


          if (sgs_data.audit_face_flux) sgs_data.audit_face_flux[4*index+i] = _h_flux * Lw_star;
          if(diagnostic){
            diagnostic[0]=eta_this;diagnostic[1]=eta_neib;diagnostic[2]=h_L*Lw_star;diagnostic[3]=h_R*Lw_star;
            diagnostic[4]=diagnostic_width_L;diagnostic[5]=diagnostic_width_R;diagnostic[6]=Lw_star;
            diagnostic[7]=h_L;diagnostic[8]=h_R;diagnostic[9]=_h_flux*Lw_star;diagnostic[10]=diagnostic[9];
            diagnostic[12]=_hU_flux.x*Lw_star;diagnostic[13]=_hU_flux.y*Lw_star;
            diagnostic[14]=_z_flux.x*Lw_star;diagnostic[15]=_z_flux.y*Lw_star;
            diagnostic[16]=u_L.x;diagnostic[17]=u_R.x;diagnostic[18]=u_L.y;diagnostic[19]=u_R.y;
            // Algebraic pressure contribution of the SAME HLL normal flux;
            // total-pressure also contains advection and numerical diffusion.
            // 这是同一 HLL 法向通量的代数压力部分；总量减压力仍含平流及数值耗散。
            Scalar ul=h_L<=h_small?0:u_L.x,ur=h_R<=h_small?0:u_R.x;
            Scalar al=sqrt(g*h_L),ar=sqrt(g*h_R),ast=fabs((al+ar)/2+(ul-ur)/4),us=(ul+ur)/2+al-ar;
            Scalar sl=h_L<=h_small?ur-2*ar:fmin(ul-al,us-ast),sr=h_R<=h_small?ul+2*al:fmax(ur+ar,us+ast);
            Scalar pl=.5*g*h_L*h_L,pr=.5*g*h_R*h_R,p=0;
            if(h_L>h_small||h_R>h_small)p=sl>=0?pl:(sr<=0?pr:(sr*pl-sl*pr)/(sr-sl));
            if(sgs_data.use_sgs&&prescribed_discharge)p=pl;
            diagnostic[20]=p*Lw_star;diagnostic[21]=neib.is_boundary()?1:0;
            diagnostic[22]=prescribed_discharge?1:0;diagnostic[23]=face_min_z;
          }
          if (sgs_data.balanced_face_momentum) sgs_data.balanced_face_momentum[4*index+i] = (_hU_flux+_z_flux)*Lw_star;
          if (sgs_data.riemann_face_momentum) {
            sgs_data.riemann_face_momentum[4*index+i]=_hU_flux;
            sgs_data.bed_face_momentum[4*index+i]=_z_flux;
            sgs_data.face_wet_width[4*index+i]=Lw_star;
          }
          _h_advection += _h_flux * Lw_star / volume;
          _hU_advection += (_hU_flux + _z_flux) * Lw_star / volume;

        }
        h_advection[index] = _h_advection;
        hU_advection[index] = _hU_advection;
        
}
    HEMI_DEV_CALLABLE_INLINE Vector2 manning(Vector2 S_b, Scalar C_f, Scalar dt, Vector2 U){
      // Solve the existing fixed-C_f implicit equation exactly:
      // u + dt*C_f*|u|*u = b = U + dt*S_b.
      // u is parallel to b; rationalizing its positive quadratic root avoids
      // cancellation at small drag and premature Newton termination at large
      // drag. Keep the historical function name for internal compatibility.
      // 精确求解固定 C_f 的隐式方程。速度与右端 b 平行；正根有理化避免小摩阻时
      // 的相消及大摩阻时 Newton 迭代过早终止。保留历史函数名以兼容内部调用。
      // Preserve the frozen device expression; make its fused host rounding explicit.
      // 保留冻结设备端表达式，在主机端显式采用其融合舍入顺序。
#ifdef __CUDA_ARCH__
      Vector2 b = U + dt*S_b;
#else
      Vector2 b(std::fma(dt,S_b.x,U.x),std::fma(dt,S_b.y,U.y));
#endif
#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA && !defined(__CUDA_ARCH__)
      Scalar speed=sgcpu::math_audit::sample(2,b.x,b.y,GC::cpu_math::hypot(b.x,b.y));
#elif defined(__CUDA_ARCH__)
      Scalar speed = hypot(b.x,b.y);
#else
      // Independent norm probes define this arithmetic compatibility; no case tuning.
      // 算术兼容性由独立模长探针确定，不按案例调节；冻结设备表达式保持不变。
      Scalar speed = GC::cpu_math::hypot(b.x,b.y);
#endif
#ifdef __CUDA_ARCH__
      Scalar scale = 2.0/(1.0+sqrt(1.0+4.0*dt*C_f*speed));
#else
      Scalar scale = 2.0/(1.0+sqrt(std::fma(4.0*dt*C_f,speed,1.0)));
#endif
      return scale*b;
    }
template<class S,class Lookup>
HEMI_DEV_CALLABLE_INLINE void friction_cell(unsigned index,Scalar* gravity, Scalar* manning_coeff, Scalar* h, Vector* hU, Vector* hU_advection, Scalar dt, unsigned int size, Scalar* cell_volume, S sgs_data,const Lookup& lookup){
      
        auto g_ = gravity[index];
        auto manning_ = manning_coeff[index];
        auto h_ = h[index];
        auto hU_ = hU[index];
        auto hU_advection_ = hU_advection[index];
        Scalar h_small = 1.0e-10;
        Scalar vol_small = 1.0e-10;
        // Scalar f_min = 0.0; // minimum wet fraction to avoid too large hydraulic radius
        // Scalar R_min = 1.0e-10; // minimum hydraulic radius to avoid too large Manning term
        Scalar R = h_; // hydraulic radius
        Scalar cell_area = cell_volume[index]; // for 2D, cell area = cell volume
        
        if (h_ * cell_area < vol_small){
#ifdef __CUDA_ARCH__
          hU[index] = hU_ + dt * hU_advection_;  // dry cell, no friction applied
#else
          // The dry update has the same fused vector multiply-add as the wet RHS.
          // 干格更新与湿格右端项使用相同的融合向量乘加。
          hU[index] = Vector2(std::fma(dt,hU_advection_.x,hU_.x),std::fma(dt,hU_advection_.y,hU_.y));
#endif
        }
        else{
          // Iterative fully implicit scheme
          // Default: use coarse equivalent depth h_ in the standard 2D Manning term.
          // If SGS Aw tables are available, use equivalent hydraulic radius R = h_wet = h_cell / f_wet = h_cell / (A_wet / A_cell) in the
          // Manning friction coefficient (but keep velocity based on h_).

          if (sgs_data.use_sgs) {
            Scalar vol=h_*cell_area;
            Scalar eta=sgs::eta(sgs_data,index,vol,lookup);
            Scalar wet_area=sgs::wet_area(sgs_data,index,eta,lookup);
            // A flat wet cell has its full valid area, not zero wet area.
            // 平底湿格的湿面积为其完整有效面积，而非零。
            if (wet_area>0.0) R=vol/wet_area;
          }

#if PYPIMS_ENABLE_AUDIT && PYPIMS_ENABLE_CUDA && !defined(__CUDA_ARCH__)
          Scalar C_f=g_*manning_*manning_*sgcpu::math_audit::sample(1,R,-4.0/3.0,GC::cpu_math::inverse_four_thirds(R));
#elif !defined(__CUDA_ARCH__)
          Scalar C_f = g_*manning_*manning_*GC::cpu_math::inverse_four_thirds(R);
#else
          Scalar C_f = g_*manning_*manning_*pow(R, -4.0 / 3.0);
#endif
          Vector2 U_ = hU_ / h_;
          Vector2 acc_ = hU_advection_ / h_;
          Vector2 U_1 = sgs::manning(acc_, C_f, dt, U_);
          hU[index] = U_1 * h_;
          if(sgs_data.audit_local_cells){
            Scalar* d=sgs_data.audit_local_cells+20*index;Vector2 b=U_+dt*acc_;
            Vector2 exact=2.0*b/(1.0+sqrt(1.0+4.0*dt*C_f*norm(b)));
            Vector2 residual=U_1+dt*C_f*norm(U_1)*U_1-b;
            d[9]=C_f;d[10]=norm(residual);d[11]=norm(U_1-exact);
            d[12]=hU_.x;d[13]=hU_.y;d[14]=hU[index].x;d[15]=hU[index].y;
            d[16]=hU_advection_.x;d[17]=hU_advection_.y;d[18]=norm(b);d[19]=R;
          }
          
// Non-iterative fully-implicit scheme
 /*       Scalar C_f = g_*manning_*manning_*pow(h_, -4.0 / 3.0);
          Vector2 m_ = hU[index] + dt*hU_advection_;
          Vector2 U_ = m_ / h_;
          Scalar vel = norm(U_);
          Scalar alpha = (1.0 - sqrt(1.0 + 4.0*dt*C_f*vel)) / (1e-10 - 2.0*dt*C_f*vel);
          hU[index] = alpha*m_; */
// Point implicit version 1 (Song et al. 2011)
          /* Scalar C_f = g_*manning_*manning_*pow(h_, -4.0 / 3.0);
          Vector2 m_ = hU[index] + dt*hU_advection_;
          Vector2 U_ = hU_ / h_;
          Scalar vel = norm(U_);
          Scalar alpha = 1.0 / (1 + dt*C_f*vel);
          hU[index] = alpha*m_; */
          //Scalar C_f = g_*manning_*manning_*pow(h_, -1.0 / 3.0);
          //Scalar D_x = 0.0, D_y = 0.0;
          //Vector2 U_ = hU_ / h_;
          //if (norm(U_) > 1e-10){
          //  D_x = dt*C_f / (h_)*norm(U_);
          //  D_y = dt*C_f / (h_)*norm(U_);
          //}
          //Vector2 hU_1 = 0.0;
          //hU_1.x = (hU_.x + dt*hU_advection_.x) / (1 + D_x);
          //hU_1.y = (hU_.y + dt*hU_advection_.y) / (1 + D_y);
          //hU[index] = hU_1;
// Point Implicit version 2
/*        Scalar C_f = g_*manning_*manning_*pow(h_, -1.0 / 3.0);
          Scalar D_x = 0.0, D_y = 0.0;
          Vector2 U_ = hU_ / h_;          
          if (norm(U_) > 1e-10){
            D_x = dt*C_f / (h_)*(2.0*U_.x*U_.x + U_.y* U_.y) / norm(U_);
            D_y = dt*C_f / (h_)*(U_.x*U_.x + 2.0*U_.y* U_.y) / norm(U_);
          }
          Vector2 hU_1 = 0.0;
          Scalar S_fx = 0.0;
          Scalar S_fy = 0.0;
          S_fx = -C_f *U_.x*norm(U_);
          S_fy = -C_f *U_.y*norm(U_);
          hU_1.x = (dt*hU_advection_.x + dt*S_fx )/ (1 + D_x);
          hU_1.y = (dt*hU_advection_.y + dt*S_fy )/ (1 + D_y);
          hU[index] = hU_ + hU_1;  */
// Point Implicit Liang
/*          hU_ = hU[index] +dt*hU_advection_;
          Scalar C_f = g_*manning_*manning_*pow(h_, -1.0 / 3.0);
          Scalar D_x = 0.0, D_y = 0.0;
          Vector2 U_ = hU_ / h_;          
          if (norm(U_) > 1e-10){
            D_x = dt*C_f / (h_)*(2.0*U_.x*U_.x + U_.y* U_.y) / norm(U_);
            D_y = dt*C_f / (h_)*(U_.x*U_.x + 2.0*U_.y* U_.y) / norm(U_);
          }
          Scalar S_fx = 0.0;
          Scalar S_fy = 0.0;
          S_fx = -C_f *U_.x*norm(U_);
          S_fy = -C_f *U_.y*norm(U_);
          hU_.x = hU_.x + dt*S_fx/ (1 + D_x);
          hU_.y = hU_.y + dt*S_fy/ (1 + D_y);
          hU[index] = hU_;  */
        }
        
}
template<class S,class Lookup>
HEMI_DEV_CALLABLE_INLINE void cfl_cell(unsigned index,Scalar* gravity,
                                     Scalar* h,
                                     Vector2* hU,
                                     Scalar* cell_volumes,
                                     Scalar* dt_array,
                                     Scalar Courant_,
                                     unsigned int N,
                                     S sgs_data,const Lookup& lookup){ 
    
      auto gravity_ = gravity[index];
      auto h_ = h[index];
      auto hU_ = hU[index];
      dt_array[index] = 3e35;  // initialize with a large value
      // Halo replicas cannot determine the global time step.
      // 晕区副本不参与全域时间步归约。
      if(sgs_data.owned_cells && !sgs_data.owned_cells[index]) {
        return;
      }

      Scalar h_small = 1.0e-10; // m, threshold for water depth
      Scalar vol_small = 1.0e-6; // m^3, SGS cell volume threshold for dry/wet
      Scalar speed_small = 1.0e-10; // m/s, threshold for characteristic speed

      // Subgrid: only wave speed uses h_eff = area_wet_face / width_wet_face.
      // Velocity u is still computed from coarse depth: u = hU / h.
      Scalar speed_max = 1.0e-10;   // positive characteristic speed
      Scalar cell_area = cell_volumes[index];
      Scalar vol = h_ * cell_area;
      // Ordinary-grid mode has no SGS device arrays.
      // 普通网格模式不包含 SGS 设备数组。
      if (!sgs_data.use_sgs) {
        if (h_ > h_small) {
          Scalar c = sqrt(gravity_ * h_);
          Scalar speed = fmax(fabs(hU_.x / h_), fabs(hU_.y / h_)) + c;
          dt_array[index] = Courant_ * sqrt(cell_area) / speed;
        }
        return;
      }
      Scalar max_vol = sgs_data.d_cell_max_vol[index];

      float face_min_z = 0.0f;
      float face_max_z = 0.0f;
      float face_max_area = 0.0f;
      float face_max_width = 0.0f;
      typename S::texture_type tex_area = {};
      typename S::texture_type tex_width = {};
      float zmin = sgs_data.d_cell_min_z[index];
      float zmax = sgs_data.d_cell_max_z[index];

      Vector2 u_ = {};
      Scalar eta = {};
      
      
      if (vol > vol_small){
        u_ = hU_ / h_;

      eta = sgs::eta(sgs_data,index,vol,lookup);

      int row_idx = index;
      for (Flag i = 0; i < 4; ++i){
      if (i == 1) { // Right (East)
          tex_area = sgs_data.tex_face_e_area;
          tex_width = sgs_data.tex_face_e_width;
          face_min_z = sgs_data.d_face_e_min_z[row_idx];
          face_max_z = sgs_data.d_face_e_max_z[row_idx];
          face_max_area = sgs_data.d_face_e_max_area[row_idx];
          face_max_width = sgs_data.d_face_e_max_width[row_idx];
      } else if (i == 3) { // Left (West)
          tex_area = sgs_data.tex_face_w_area;
          tex_width = sgs_data.tex_face_w_width;
          face_min_z = sgs_data.d_face_w_min_z[row_idx];
          face_max_z = sgs_data.d_face_w_max_z[row_idx];
          face_max_area = sgs_data.d_face_w_max_area[row_idx];
          face_max_width = sgs_data.d_face_w_max_width[row_idx];
      } else if (i == 2) { // Top (North)
        tex_area = sgs_data.tex_face_n_area;
        tex_width = sgs_data.tex_face_n_width;
        face_min_z = sgs_data.d_face_n_min_z[row_idx];
        face_max_z = sgs_data.d_face_n_max_z[row_idx];
        face_max_area = sgs_data.d_face_n_max_area[row_idx];
        face_max_width = sgs_data.d_face_n_max_width[row_idx];
      } else if (i == 0) { // Bottom (South)
          tex_area = sgs_data.tex_face_s_area;
          tex_width = sgs_data.tex_face_s_width;
          face_min_z = sgs_data.d_face_s_min_z[row_idx];
          face_max_z = sgs_data.d_face_s_max_z[row_idx];
          face_max_area = sgs_data.d_face_s_max_area[row_idx];
          face_max_width = sgs_data.d_face_s_max_width[row_idx];
      }

      float area_L = 0.0f;
      float width_L = 0.0f;

      if (eta >= face_max_z) {
          width_L = face_max_width;
#ifdef __CUDA_ARCH__
          area_L = face_max_area + (eta - face_max_z) * face_max_width;
#else
          area_L = fused_geometry_area(eta,face_max_z,face_max_area,face_max_width);
#endif
        } else if (eta <= face_min_z) {
          area_L = 0.0f;
          width_L = 0.0f;
        } else {
#ifdef __CUDA_ARCH__
          float u_tex_L = (eta - face_min_z) / (face_max_z - face_min_z) * (sgs_data.num_levels - 1) + 0.5f;
#else
          float u_tex_L = fused_geometry_coordinate((eta-face_min_z)/(face_max_z-face_min_z),sgs_data.num_levels);
#endif
          area_L = lookup(tex_area, u_tex_L, row_idx + 0.5f);
          width_L = lookup(tex_width, u_tex_L, row_idx + 0.5f);
      }

        Scalar h_L = (width_L > 0.0) ? (area_L / width_L) : 0.0;
        Scalar c_cound = sqrt(gravity_ * h_L);
        if ((i == 1) || (i == 3)) { // East or West face
          speed_max = fmax(speed_max, c_cound + fabs(u_.x));
        } else { // North or South face
          speed_max = fmax(speed_max, c_cound + fabs(u_.y));
        }

      
    }

        Scalar dl = sqrt(cell_area);
        if (speed_max > speed_small) {
        dt_array[index] = Courant_ * dl / speed_max;
        }
      }
      
}
template<class S>
HEMI_DEV_CALLABLE_INLINE void draining_cell(unsigned j,Scalar* h,Scalar* area,unsigned n,S s){
        Scalar outgoing=0;for(unsigned k=0;k<4;++k)outgoing+=fmax(s.audit_face_flux[4*j+k],0.0);
        s.draining_factor[j]=outgoing>0?fmin(1.0,fmax(h[j],0.0)*area[j]/(s.step_dt*outgoing)):1.0;
      }
template<class S>
HEMI_DEV_CALLABLE_INLINE void limited_cell(unsigned j,Scalar* area,unsigned n,ShortDualHandle* neighbours,unsigned stride,
                                     Scalar* dh,Vector* dq,S s){
        Scalar mass=0;Vector momentum(0.0);
        for(unsigned k=0;k<4;++k) {
          auto nb=neighbours[k*stride+j];Scalar q=s.audit_face_flux[4*j+k];
          Scalar factor=s.use_sgs?(q>0?s.draining_factor[j]:(!nb.is_boundary()?s.draining_factor[nb.get_global_id()]:1.0)):1.0;
          // Keep hydrostatic pressure and bed correction paired. At rest their
          // sum vanishes; no separate scaling can create a spurious bed force.
          // 静水压力和床面修正配对缩放；静止时二者之和为零，避免独立缩放产生虚假力。
          if(s.use_sgs){
#ifdef __CUDA_ARCH__
            mass+=q*factor;momentum+=s.balanced_face_momentum[4*j+k]*factor;
#else
            // The device stores each limited mass product before accumulating it.
            // 设备端限流质量乘积需写回缓冲区，先舍入乘积，再按固定面顺序求和。
            mass=add_rn(mass,mul_rn(q,factor));
            // Momentum has no matching product store and retains its fused update.
            // 动量没有对应乘积写回，仍保留融合累加的舍入顺序。
            const Vector f=s.balanced_face_momentum[4*j+k];
            momentum.x=std::fma(f.x,factor,momentum.x);
            momentum.y=std::fma(f.y,factor,momentum.y);
#endif
          }
          else{mass+=q/area[j];momentum+=s.balanced_face_momentum[4*j+k]/area[j];}
          s.audit_face_flux[4*j+k]=q*factor;
          if(s.audit_local_faces){s.audit_local_faces[24*(4*j+k)+10]=q*factor;s.audit_local_faces[24*(4*j+k)+11]=factor;}
        }
        dh[j]=s.use_sgs?mass/area[j]:mass;dq[j]=s.use_sgs?momentum/area[j]:momentum;
      }
HEMI_DEV_CALLABLE_INLINE void source_cell(unsigned index,Scalar* h, Vector2* hU, Scalar* hydraulic_conductivity, Scalar* capillary_head, Scalar* water_content_diff, Scalar* culmulative_depth, Scalar* precipitation, Scalar* sewer_sink, Scalar delta_t, unsigned int size){
        Scalar small_value = 1e-10;
        Scalar _h = h[index];
        Scalar _precipitation = precipitation[index];
        Scalar _sewer_sink = sewer_sink[index];
        Vector2 _hU = hU[index];
        Vector2 U = Vector2(0.0, 0.0); 
        if(_h > small_value){
          U = _hU/_h;
        }
        Scalar K_s = hydraulic_conductivity[index];
        Scalar phi_s = capillary_head[index];
        Scalar delta_theta = water_content_diff[index];
        Scalar F_0 = culmulative_depth[index];
        Scalar total_head = phi_s + _h;
        Scalar F_1 = 0.5*(F_0 + delta_t*K_s + sqrt((F_0 + delta_t*K_s)*(F_0 + delta_t*K_s)+4.0*delta_t*K_s*total_head*delta_theta));
        Scalar delta_F = fmax(0.0,fmin(_h,F_1 - F_0));
        culmulative_depth[index] += delta_F;
#ifdef __CUDA_ARCH__
        Scalar h1 = _h - delta_F + (_precipitation - _sewer_sink)*delta_t;
        Scalar h2 = _h - delta_F - _sewer_sink*delta_t;
#else
        // Match device source updates without changing the infiltration formula.
        // 与设备端源项更新的舍入保持一致，入渗公式保持不变。
        Scalar h1 = std::fma(_precipitation-_sewer_sink,delta_t,_h-delta_F);
        Scalar h2 = std::fma(-_sewer_sink,delta_t,_h-delta_F);
#endif
        h[index] = fmax(h1, 0.0);
        hU[index] = fmax(h2, 0.0)*U;
        }
}}
