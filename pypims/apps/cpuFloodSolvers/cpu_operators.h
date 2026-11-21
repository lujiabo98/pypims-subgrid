#pragma once
#include "cpu_data.h"
// Keep OpenMP dispatch separate from numerical template instantiation.
// OpenMP 调度与数值模板实例化分开编译。
namespace sgcpu { namespace ops {
void cartesian_cell(unsigned index,Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Vector* cell_centres, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection, View sgs_data, ShortTripleFlag* h_type, ShortTripleFlag* hu_type,const Lookup& lookup);
void friction_cell(unsigned index,Scalar* gravity, Scalar* manning_coeff, Scalar* h, Vector* hU, Vector* hU_advection, Scalar dt, unsigned int size, Scalar* cell_volume, View sgs_data,const Lookup& lookup);
void cfl_cell(unsigned index,Scalar* gravity,
                                     Scalar* h,
                                     Vector2* hU,
                                     Scalar* cell_volumes,
                                     Scalar* dt_array,
                                     Scalar Courant_,
                                     unsigned int N,
                                     View sgs_data,const Lookup& lookup);
void draining_cell(unsigned j,Scalar* h,Scalar* area,unsigned n,View s);
void limited_cell(unsigned j,Scalar* area,unsigned n,ShortDualHandle* neighbours,unsigned stride,
                                     Scalar* dh,Vector* dq,View s);
void source_cell(unsigned index,Scalar* h, Vector2* hU, Scalar* hydraulic_conductivity, Scalar* capillary_head, Scalar* water_content_diff, Scalar* culmulative_depth, Scalar* precipitation, Scalar* sewer_sink, Scalar delta_t, unsigned int size);
}}
