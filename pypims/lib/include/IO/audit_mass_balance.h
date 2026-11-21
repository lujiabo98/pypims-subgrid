#ifndef SGS_AUDIT_MASS_BALANCE_H
#define SGS_AUDIT_MASS_BALANCE_H
#include <fstream>
#include <iomanip>
#include <vector>
#include <algorithm>
#include <limits>

// Optional host-side diagnostics. No update of the numerical state.
// 可选的主机端诊断，不更新数值状态。
class SGSMassAudit {
  bool enabled_;
  bool owns_flux_=false;
  size_t n_, stride_;
  GC::Scalar* device_flux_;
  GC::Scalar* device_limiter_=nullptr;
  std::vector<GC::Scalar> limiter_;
  std::vector<int> owned_;
  std::vector<float> maximum_table_volume_;
  std::vector<GC::Scalar> area_,before_,adv_,after_,rain_,sink_,f0_,f1_,flux_;
  std::vector<GC::ShortDualHandle> neighbours_;
  std::vector<GC::ShortTripleFlag> boundary_;
  std::ofstream csv_;
  double initial_,cum_boundary_,cum_rain_,cum_infil_,cum_sink_,cum_clip_;
  unsigned long long step_;
  int sources_;
  template<class T> void copy(std::vector<T>& dst,T* src) {
    checkCuda(cudaMemcpy(dst.data(),src,dst.size()*sizeof(T),cudaMemcpyDeviceToHost));
  }
  double volume(const std::vector<GC::Scalar>& h) {
    double v=0;for(size_t j=0;j<n_;++j)if(owned_.empty()||owned_[j])v+=h[j]*area_[j];return v;
  }
public:
  SGSMassAudit(GC::cuFvMappedField<GC::Scalar,GC::on_cell>& h,
               GC::cuFvMappedField<GC::Vector,GC::on_cell>& hU, GC::SGS_Data& s,const std::string& root="."):
    enabled_(std::ifstream(root+"/input/audit_mass_balance.enabled").good()),n_(h.data.size()),stride_(h.mesh->cell_neighbours.length()),device_flux_(nullptr),
    initial_(0),cum_boundary_(0),cum_rain_(0),cum_infil_(0),cum_sink_(0),cum_clip_(0),step_(0),sources_(0) {
    if(!enabled_)return;
    // Only physical cells enter budgets. / 仅物理格参与水量统计。
    if(s.owned_cells){owned_.resize(n_);checkCuda(cudaMemcpy(owned_.data(),s.owned_cells,n_*sizeof(int),cudaMemcpyDeviceToHost));}
    if(s.use_sgs) {
      device_limiter_=s.draining_factor;
      if(device_limiter_)limiter_.resize(n_);
      maximum_table_volume_.resize(n_);copy(maximum_table_volume_,s.d_cell_max_vol);
    }
    area_.resize(n_);before_.resize(n_);adv_.resize(n_);after_.resize(n_);rain_.resize(n_);sink_.resize(n_);f0_.resize(n_);f1_.resize(n_);flux_.resize(4*n_);
    neighbours_.resize(4*stride_);boundary_.resize(hU.boundary.size());
    copy(area_,h.mesh->cell_volumes.dev_ptr());copy(before_,h.data.dev_ptr());copy(neighbours_,h.mesh->cell_neighbours.dev_ptr());copy(boundary_,hU.boundary.dev_ptr());
    for(auto v:boundary_)sources_=std::max(sources_,int(v.getz())+1);
    device_flux_=s.audit_face_flux;
    if(!device_flux_) {checkCuda(cudaMalloc(&device_flux_,4*n_*sizeof(GC::Scalar)));s.audit_face_flux=device_flux_;owns_flux_=true;}
    initial_=volume(before_);
    csv_.open(root+"/output/mass_balance.csv");csv_<<std::setprecision(17);
    csv_<<"step,time_s,dt_s,volume_m3,boundary_in_m3,boundary_out_m3,rain_m3,infiltration_m3,sewer_m3,clipping_m3,negative_infiltration_m3,internal_flux_residual_m3,advection_residual_m3,cumulative_balance_residual_m3,min_h_after_advection_m,cumulative_boundary_net_out_m3,cumulative_rain_m3,cumulative_infiltration_m3,cumulative_sewer_m3,cumulative_clipping_m3";
    for(int j=0;j<sources_;++j)csv_<<",boundary_source_"<<j<<"_net_out_m3";
    csv_<<",limited_cells,min_draining_factor,cells_above_volume_table,cells_negative_volume\n";
  }
  bool enabled()const{return enabled_;}
  void begin(GC::cuFvMappedField<GC::Scalar,GC::on_cell>& h, GC::cuFvMappedField<GC::Scalar,GC::on_cell>& f) {
    if(!enabled_)return;copy(before_,h.data.dev_ptr());copy(f0_,f.data.dev_ptr());
  }
  void after_advection(GC::cuFvMappedField<GC::Scalar,GC::on_cell>& h) {
    if(enabled_)copy(adv_,h.data.dev_ptr());
  }
  void finish(double time,double dt,GC::cuFvMappedField<GC::Scalar,GC::on_cell>& h,
              GC::cuFvMappedField<GC::Scalar,GC::on_cell>& rain,GC::cuFvMappedField<GC::Scalar,GC::on_cell>& sink,
              GC::cuFvMappedField<GC::Scalar,GC::on_cell>& f) {
    if(!enabled_)return;
    copy(after_,h.data.dev_ptr());copy(rain_,rain.data.dev_ptr());copy(sink_,sink.data.dev_ptr());copy(f1_,f.data.dev_ptr());copy(flux_,device_flux_);
    if(device_limiter_)copy(limiter_,device_limiter_);
    size_t limited=0,above=0,negative=0;double min_factor=1;
    double bin=0,bout=0,internal=0,rv=0,iv=0,sv=0,clip=0,neg_infil=0,minh=std::numeric_limits<double>::max();
    std::vector<double> bysource(sources_,0.0);
    for(size_t j=0;j<n_;++j){
      if(!owned_.empty()&&!owned_[j])continue;
      minh=std::min(minh,double(adv_[j]));rv+=rain_[j]*dt*area_[j];sv+=sink_[j]*dt*area_[j];
      if(device_limiter_){min_factor=std::min(min_factor,double(limiter_[j]));limited+=limiter_[j]<1.0;}
      if(!maximum_table_volume_.empty())above+=after_[j]*area_[j]>maximum_table_volume_[j];
      negative+=after_[j]<0;
      double df=f1_[j]-f0_[j];iv+=df*area_[j];neg_infil+=std::max(-df,0.0)*area_[j];
      clip+=std::max(-(adv_[j]-df+(rain_[j]-sink_[j])*dt),0.0)*area_[j];
      for(int face=0;face<4;++face){
        double qv=flux_[4*j+face]*dt;auto nb=neighbours_[face*stride_+j];
        if(nb.is_boundary()) {bin+=std::max(-qv,0.0);bout+=std::max(qv,0.0);bysource[boundary_[nb.get_global_id()].getz()]+=qv;}
        else internal+=qv;
      }
    }
    double net=bout-bin;cum_boundary_+=net;cum_rain_+=rv;cum_infil_+=iv;cum_sink_+=sv;cum_clip_+=clip;
    double v=volume(after_),adv_residual=volume(adv_)-volume(before_)+net+internal;
    double residual=v-(initial_-cum_boundary_+cum_rain_-cum_infil_-cum_sink_+cum_clip_);
    csv_<<step_++<<','<<time+dt<<','<<dt<<','<<v<<','<<bin<<','<<bout<<','<<rv<<','<<iv<<','<<sv<<','<<clip<<','<<neg_infil<<','<<internal<<','<<adv_residual<<','<<residual<<','<<minh<<','<<cum_boundary_<<','<<cum_rain_<<','<<cum_infil_<<','<<cum_sink_<<','<<cum_clip_;
    for(double q:bysource)csv_<<','<<q;
    csv_<<','<<limited<<','<<min_factor<<','<<above<<','<<negative<<'\n';if(step_%100==0)csv_.flush();
  }
  ~SGSMassAudit(){if(device_flux_ && owns_flux_)cudaFree(device_flux_);}
};
#endif
