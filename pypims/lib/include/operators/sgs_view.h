#pragma once
#include "Vector.h"
#include "Flag.h"
// Shared non-owning numerical data view; storage belongs to each backend.
// 共用非拥有型数值视图，内存由各计算后端管理。
namespace GC {
  template<class Texture> struct SGSView {
    using texture_type=Texture;
    bool use_sgs;
    int num_levels;
    int sgs_ratio;
    Texture tex_vol;
    Texture tex_z;
    Texture tex_z_from_vol;
    Texture tex_face_e_area;
    Texture tex_face_n_area;
    Texture tex_face_w_area;
    Texture tex_face_s_area;
    Texture tex_face_e_width;
    Texture tex_face_n_width;
    Texture tex_face_w_width;
    Texture tex_face_s_width;
    float* d_cell_min_z;
    float* d_cell_max_z;
    float* d_cell_max_vol;
    float* d_face_e_min_z;
    float* d_face_e_max_z;
    float* d_face_e_max_area;
    float* d_face_e_max_width;
    float* d_face_n_min_z;
    float* d_face_n_max_z;
    float* d_face_n_max_area;
    float* d_face_n_max_width;
    float* d_face_w_min_z;
    float* d_face_w_max_z;
    float* d_face_w_max_area;
    float* d_face_w_max_width;
    float* d_face_s_min_z;
    float* d_face_s_max_z;
    float* d_face_s_max_area;
    float* d_face_s_max_width;

    // Per-cell wetted area/perimeter curves for equivalent hydraulic radius
    Texture tex_cell_aw;
    Texture tex_cell_pw;
    float* d_cell_max_aw;
    float* d_cell_max_pw;
    Scalar* audit_face_flux; // optional [cell, S/E/N/W] outward volume flux, m3/s
    Scalar* draining_factor;
    Vector* balanced_face_momentum;
    Scalar step_dt;
    Scalar* audit_local_faces; // optional [cell,face,24], diagnostic writes only
    Scalar* audit_local_cells; // optional [cell,20], diagnostic writes only
    const int* owned_cells; // 1=physical owner, 0=halo; null means all owned / 1=物理格，0=晕区，空指针表示全域
    Vector* riemann_face_momentum; // unscaled outward Riemann flux / 未乘湿宽的外向 Riemann 通量
    Vector* bed_face_momentum; // local bed correction, never exchanged / 本侧床面修正，不作反对称交换
    Scalar* face_wet_width; // width used by both face states / 面两侧共用湿宽
  };
}
