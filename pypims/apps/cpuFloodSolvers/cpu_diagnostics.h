#pragma once
#include "cpu_data.h"
namespace sgcpu {
// Diagnostics only read state; fixed cell order makes their sums reproducible.
// 诊断仅读取状态，固定格顺序使累加不随 OpenMP 线程数改变。
class MassAudit {
 bool on_;size_t step_=0;const std::vector<double>& area_;const std::vector<ShortDualHandle>& nb_;
 const std::vector<ShortTripleFlag>& bc_;View& s_;std::vector<double> before_,adv_,f0_;std::ofstream csv_;
 double initial_=0,cb_=0,cr_=0,ci_=0,cs_=0,cc_=0;size_t sources_=0;
 double volume(const std::vector<double>& h){double v=0;for(size_t j=0;j<h.size();++j)v+=h[j]*area_[j];return v;}
public:
 MassAudit(const std::string& root,const std::vector<double>& h,const std::vector<double>& area,const std::vector<ShortDualHandle>& nb,const std::vector<ShortTripleFlag>& bc,View& s):
 on_(exists(root+"/input/audit_mass_balance.enabled")),area_(area),nb_(nb),bc_(bc),s_(s){
  if(!on_)return;for(auto c:bc_)sources_=std::max(sources_,size_t(c.getz())+1);initial_=volume(h);
  csv_.open(root+"/output/mass_balance.csv");csv_<<std::setprecision(17);
  csv_<<"step,time_s,dt_s,volume_m3,boundary_in_m3,boundary_out_m3,rain_m3,infiltration_m3,sewer_m3,clipping_m3,negative_infiltration_m3,internal_flux_residual_m3,advection_residual_m3,cumulative_balance_residual_m3,min_h_after_advection_m,cumulative_boundary_net_out_m3,cumulative_rain_m3,cumulative_infiltration_m3,cumulative_sewer_m3,cumulative_clipping_m3";
  for(size_t j=0;j<sources_;++j)csv_<<",boundary_source_"<<j<<"_net_out_m3";
  csv_<<",limited_cells,min_draining_factor,cells_above_volume_table,cells_negative_volume\n";
 }
 bool enabled()const{return on_;}
 void begin(const std::vector<double>& h,const std::vector<double>& f){if(on_){before_=h;f0_=f;}}
 void advection(const std::vector<double>& h){if(on_)adv_=h;}
 void finish(double t,double dt,const std::vector<double>& h,const std::vector<double>& rain,const std::vector<double>& sink,const std::vector<double>& f){
  if(!on_)return;size_t n=h.size(),limited=0,above=0,negative=0;double mf=1,bin=0,bout=0,in=0,rv=0,iv=0,sv=0,clip=0,ni=0,mh=std::numeric_limits<double>::max();std::vector<double> sources(sources_,0);
  for(size_t j=0;j<n;++j){mh=std::min(mh,adv_[j]);rv+=rain[j]*dt*area_[j];sv+=sink[j]*dt*area_[j];
   if(s_.use_sgs){mf=std::min(mf,s_.draining_factor[j]);limited+=s_.draining_factor[j]<1;above+=h[j]*area_[j]>s_.d_cell_max_vol[j];}
   negative+=h[j]<0;double df=f[j]-f0_[j];iv+=df*area_[j];ni+=std::max(-df,0.)*area_[j];clip+=std::max(-(adv_[j]-df+(rain[j]-sink[j])*dt),0.)*area_[j];
   for(size_t k=0;k<4;++k){double q=s_.audit_face_flux[4*j+k]*dt;auto nb=nb_[k*n+j];if(nb.is_boundary()){bin+=std::max(-q,0.);bout+=std::max(q,0.);sources[bc_[nb.get_global_id()].getz()]+=q;}else in+=q;}}
  double net=bout-bin;cb_+=net;cr_+=rv;ci_+=iv;cs_+=sv;cc_+=clip;double v=volume(h),ar=volume(adv_)-volume(before_)+net+in,res=v-(initial_-cb_+cr_-ci_-cs_+cc_);
  csv_<<step_++<<','<<t+dt<<','<<dt<<','<<v<<','<<bin<<','<<bout<<','<<rv<<','<<iv<<','<<sv<<','<<clip<<','<<ni<<','<<in<<','<<ar<<','<<res<<','<<mh<<','<<cb_<<','<<cr_<<','<<ci_<<','<<cs_<<','<<cc_;
  for(double v:sources)csv_<<','<<v;csv_<<','<<limited<<','<<mf<<','<<above<<','<<negative<<'\n';if(step_%100==0)csv_.flush();
 }
};

class LocalAudit {
 bool on_=false;View& s_;size_t n_;double last_=-1,written_=-1;std::vector<int> ids_;
 std::vector<double> faces_,cells_,sums_;std::vector<std::pair<double,double>> windows_;std::ofstream detail_,global_;
public:
 LocalAudit(const std::string& root,size_t n,View& s):s_(s),n_(n){
  std::ifstream f(root+"/input/audit_local.dat");if(!f)return;require(s.use_sgs,"Local SGS diagnostics require SGS");on_=true;
  int nw;require(bool(f>>nw)&&nw>=0,"Invalid diagnostic windows");for(int j=0;j<nw;++j){double a,b;require(bool(f>>a>>b)&&is_finite(a)&&is_finite(b)&&a<=b,"Invalid diagnostic interval");windows_.push_back({a,b});}
  int id;while(f>>id){require(id>=0&&size_t(id)<n,"Invalid diagnostic cell");ids_.push_back(id);}require(!ids_.empty(),"Empty diagnostic cells");
  faces_.resize(96*n);cells_.resize(20*n);sums_.resize(6*n);s.audit_local_faces=faces_.data();s.audit_local_cells=cells_.data();
  detail_.open(root+"/output/local_steps.bin",std::ios::binary);global_.open(root+"/output/local_cumulative.bin",std::ios::binary);
  std::ofstream m(root+"/output/local_cells.csv");m<<"record,cell\n";for(size_t j=0;j<ids_.size();++j)m<<j<<','<<ids_[j]<<'\n';
 }
 void begin(const std::vector<double>& h,const std::vector<Vector>& q,const std::vector<double>& area){if(!on_)return;
  for(size_t j=0;j<n_;++j){double* d=&cells_[20*j];std::fill(d,d+20,0.);double v=h[j]*area[j],e=sgs::eta(s_,j,v,Lookup{});d[0]=v;d[1]=e;d[2]=sgs::wet_area(s_,j,e,Lookup{});d[3]=q[j].x;d[4]=q[j].y;d[5]=h[j]>0?q[j].x/h[j]:0;d[6]=h[j]>0?q[j].y/h[j]:0;}}
 void finish(double t,double dt){if(!on_)return;last_=t+dt;
  for(size_t j=0;j<n_;++j){double raw=0,cut=0;for(size_t k=0;k<4;++k){auto f=&faces_[24*(4*j+k)];raw+=fmax(f[9],0.);cut+=fmax(f[9]-f[10],0.);}
   cells_[20*j+7]=s_.draining_factor[j];cells_[20*j+8]=cut*dt;sums_[6*j]+=raw*dt;sums_[6*j+1]+=cut*dt;sums_[6*j+2]+=s_.draining_factor[j]<1?dt:0.;sums_[6*j+3]=fmax(sums_[6*j+3],cells_[20*j+10]);sums_[6*j+4]=fmax(sums_[6*j+4],cells_[20*j+11]);sums_[6*j+5]+=dt;}
  bool keep=std::abs(t/900.-std::round(t/900.))<1e-9;for(auto w:windows_)keep=keep||(t>=w.first&&t<=w.second);
  if(keep){detail_.write(reinterpret_cast<char*>(&t),8);detail_.write(reinterpret_cast<char*>(&dt),8);for(int j:ids_){detail_.write(reinterpret_cast<char*>(&cells_[20*j]),160);detail_.write(reinterpret_cast<char*>(&faces_[96*j]),768);}}
  if(std::abs(last_/900.-std::round(last_/900.))<1e-9)write();
 }
 void write(){global_.write(reinterpret_cast<char*>(&last_),8);global_.write(reinterpret_cast<char*>(sums_.data()),sums_.size()*8);global_.flush();detail_.flush();written_=last_;}
 ~LocalAudit(){if(on_&&last_>=0&&last_!=written_)write();}
};
}
