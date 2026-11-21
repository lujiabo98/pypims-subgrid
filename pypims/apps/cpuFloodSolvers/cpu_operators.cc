#include "cpu_operators.h"
namespace sgcpu { namespace ops {
void cartesian_cell(unsigned index,Scalar* gravity, Scalar* h, Scalar* _h_bound, Scalar* z, Scalar* _z_bound, Vector* hU, Vector* _hU_bound, unsigned int phi_size, ShortDualHandle* cell_neigbours, unsigned int cell_neighbours_length, Vector* cell_centres, Scalar* cell_volume, Scalar* h_advection, Vector* hU_advection, View sgs_data, ShortTripleFlag* h_type, ShortTripleFlag* hu_type,const Lookup& lookup){GC::sgs::cartesian_cell(index,gravity,h,_h_bound,z,_z_bound,hU,_hU_bound,phi_size,cell_neigbours,cell_neighbours_length,cell_centres,cell_volume,h_advection,hU_advection,sgs_data,h_type,hu_type,lookup);}
void friction_cell(unsigned index,Scalar* gravity, Scalar* manning_coeff, Scalar* h, Vector* hU, Vector* hU_advection, Scalar dt, unsigned int size, Scalar* cell_volume, View sgs_data,const Lookup& lookup){GC::sgs::friction_cell(index,gravity,manning_coeff,h,hU,hU_advection,dt,size,cell_volume,sgs_data,lookup);}
void cfl_cell(unsigned index,Scalar* gravity,
                                     Scalar* h,
                                     Vector2* hU,
                                     Scalar* cell_volumes,
                                     Scalar* dt_array,
                                     Scalar Courant_,
                                     unsigned int N,
                                     View sgs_data,const Lookup& lookup){GC::sgs::cfl_cell(index,gravity,h,hU,cell_volumes,dt_array,Courant_,N,sgs_data,lookup);}
void draining_cell(unsigned j,Scalar* h,Scalar* area,unsigned n,View s){GC::sgs::draining_cell(j,h,area,n,s);}
void limited_cell(unsigned j,Scalar* area,unsigned n,ShortDualHandle* neighbours,unsigned stride,
                                     Scalar* dh,Vector* dq,View s){GC::sgs::limited_cell(j,area,n,neighbours,stride,dh,dq,s);}
void source_cell(unsigned index,Scalar* h, Vector2* hU, Scalar* hydraulic_conductivity, Scalar* capillary_head, Scalar* water_content_diff, Scalar* culmulative_depth, Scalar* precipitation, Scalar* sewer_sink, Scalar delta_t, unsigned int size){GC::sgs::source_cell(index,h,hU,hydraulic_conductivity,capillary_head,water_content_diff,culmulative_depth,precipitation,sewer_sink,delta_t,size);}
}}
