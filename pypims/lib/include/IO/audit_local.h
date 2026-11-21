#ifndef SGS_LOCAL_AUDIT_H
#define SGS_LOCAL_AUDIT_H
#include <fstream>
#include <iomanip>
#include <vector>
#include <cmath>
#include <stdexcept>
namespace sgdiag {
using namespace GC;
__global__ void initial(int n,Scalar* h,Vector* hu,Scalar* area,SGS_Data s){
 for(int j=blockIdx.x*blockDim.x+threadIdx.x;j<n;j+=blockDim.x*gridDim.x){
  Scalar* d=s.audit_local_cells+20*j;for(int k=0;k<20;++k)d[k]=0;
  double v=h[j]*area[j],eta=sgs_eta_from_volume(s,j,v);d[0]=v;d[1]=eta;d[2]=sgs_wet_area(s,j,eta);
  d[3]=hu[j].x;d[4]=hu[j].y;d[5]=h[j]>0?hu[j].x/h[j]:0;d[6]=h[j]>0?hu[j].y/h[j]:0;
 }
}
__global__ void accumulate(int n,SGS_Data s,double dt,double* sums){
 for(int j=blockIdx.x*blockDim.x+threadIdx.x;j<n;j+=blockDim.x*gridDim.x){
  if(s.owned_cells&&!s.owned_cells[j])continue;
  double raw=0,cut=0;for(int k=0;k<4;++k){Scalar* f=s.audit_local_faces+24*(4*j+k);raw+=fmax(f[9],0.);cut+=fmax(f[9]-f[10],0.);}
  s.audit_local_cells[20*j+7]=s.draining_factor[j];s.audit_local_cells[20*j+8]=cut*dt;
  sums[6*j]+=raw*dt;sums[6*j+1]+=cut*dt;sums[6*j+2]+=s.draining_factor[j]<1?dt:0.;
  sums[6*j+3]=fmax(sums[6*j+3],s.audit_local_cells[20*j+10]);
  sums[6*j+4]=fmax(sums[6*j+4],s.audit_local_cells[20*j+11]);
  sums[6*j+5]+=dt;
 }
}
__global__ void gather(int m,int* ids,SGS_Data s,double* packed){
 for(int i=blockIdx.x*blockDim.x+threadIdx.x;i<m;i+=blockDim.x*gridDim.x){int j=ids[i];
  for(int k=0;k<20;++k)packed[i*116+k]=s.audit_local_cells[j*20+k];
  for(int k=0;k<96;++k)packed[i*116+20+k]=s.audit_local_faces[j*96+k];
 }
}
}
class SGSLocalAudit {
 using Scalar=GC::Scalar;using Vector=GC::Vector;using Field=GC::cuFvMappedField<Scalar,GC::on_cell>;
 bool on_=false;int n_=0,m_=0;double last_=-1,written_=-1;int* ids_=nullptr;Scalar* faces_=nullptr;Scalar* cells_=nullptr;
 double *sums_=nullptr,*packed_=nullptr;std::vector<double> host_;std::vector<std::pair<double,double>> windows_;
 std::ofstream detail_,global_;GC::SGS_Data* s_=nullptr;
 bool face_buffers_enabled_=false,face_buffers_written_=false;std::string root_;
 // Read the actual buffers once after a positive step, without recomputing fluxes.
 // 在首个正时间步后读取实际缓冲区一次，不复算通量。
 void write_face_buffers(double t,double dt){
  if(!face_buffers_enabled_||face_buffers_written_||dt<=0)return;
  const size_t nf=4*size_t(n_);std::vector<Scalar> mass(nf),width(nf),factor(n_),raw(24*nf);
  std::vector<Vector> riemann(nf),bed(nf),balanced(nf);std::vector<int> owned(n_,1);
  checkCuda(cudaMemcpy(mass.data(),s_->audit_face_flux,nf*sizeof(Scalar),cudaMemcpyDeviceToHost));
  checkCuda(cudaMemcpy(width.data(),s_->face_wet_width,nf*sizeof(Scalar),cudaMemcpyDeviceToHost));
  checkCuda(cudaMemcpy(factor.data(),s_->draining_factor,n_*sizeof(Scalar),cudaMemcpyDeviceToHost));
  checkCuda(cudaMemcpy(raw.data(),s_->audit_local_faces,raw.size()*sizeof(Scalar),cudaMemcpyDeviceToHost));
  checkCuda(cudaMemcpy(riemann.data(),s_->riemann_face_momentum,nf*sizeof(Vector),cudaMemcpyDeviceToHost));
  checkCuda(cudaMemcpy(bed.data(),s_->bed_face_momentum,nf*sizeof(Vector),cudaMemcpyDeviceToHost));
  checkCuda(cudaMemcpy(balanced.data(),s_->balanced_face_momentum,nf*sizeof(Vector),cudaMemcpyDeviceToHost));
  if(s_->owned_cells)checkCuda(cudaMemcpy(owned.data(),s_->owned_cells,n_*sizeof(int),cudaMemcpyDeviceToHost));
  std::ofstream out(root_+"/output/face_buffers.bin",std::ios::binary);out.write((char*)&t,8);out.write((char*)&dt,8);
  for(size_t k=0;k<nf;++k){double row[11]={mass[k],raw[24*k+9],riemann[k].x,riemann[k].y,bed[k].x,bed[k].y,balanced[k].x,balanced[k].y,width[k],factor[k/4],double(owned[k/4])};out.write((char*)row,sizeof(row));}
  if(!out)throw std::runtime_error("Cannot write first-step face buffers");
  std::ofstream meta(root_+"/output/face_buffers.json");
  meta<<"{\"schema\":\"pypims-face-buffers-v1\",\"cells\":"<<n_<<",\"faces_per_cell\":4,\"dtype\":\"little-endian float64\",\"header\":[\"t_start\",\"dt\"],\"columns\":[\"limited_mass\",\"raw_mass\",\"riemann_x\",\"riemann_y\",\"bed_x\",\"bed_y\",\"balanced_x\",\"balanced_y\",\"wet_width\",\"cell_draining_factor\",\"owned\"],\"stage\":\"after limiter and friction; stored Riemann/bed/balanced buffers are pre-limiter\",\"indexing\":\"local cell, S/E/N/W; ownership is explicit\"}\n";
  if(!meta)throw std::runtime_error("Cannot write face-buffer metadata");face_buffers_written_=true;
 }
public:
 SGSLocalAudit(Field& h,GC::SGS_Data& s,const std::string& root="."){
  std::ifstream cfg(root+"/input/audit_local.dat");if(!cfg.good())return;
  root_=root;face_buffers_enabled_=std::ifstream(root+"/input/audit_face_buffers.enabled").good();
  if(!s.use_sgs)throw std::runtime_error("Local SGS diagnostic requires SGS");on_=true;s_=&s;n_=h.data.size();
  int nw;cfg>>nw;for(int j=0;j<nw;++j){double a,b;cfg>>a>>b;windows_.emplace_back(a,b);}
  std::vector<int> ids;int id;while(cfg>>id){if(id<0||id>=n_)throw std::runtime_error("Invalid diagnostic cell");ids.push_back(id);}m_=ids.size();
  if(!m_)throw std::runtime_error("Empty diagnostic selection");
  checkCuda(cudaMalloc(&ids_,m_*sizeof(int)));checkCuda(cudaMemcpy(ids_,ids.data(),m_*sizeof(int),cudaMemcpyHostToDevice));
  checkCuda(cudaMalloc(&faces_,96*n_*sizeof(Scalar)));checkCuda(cudaMalloc(&cells_,20*n_*sizeof(Scalar)));
  checkCuda(cudaMalloc(&sums_,6*n_*sizeof(double)));checkCuda(cudaMemset(sums_,0,6*n_*sizeof(double)));
  checkCuda(cudaMalloc(&packed_,116*m_*sizeof(double)));s.audit_local_faces=faces_;s.audit_local_cells=cells_;host_.resize(116*m_);
  detail_.open(root+"/output/local_steps.bin",std::ios::binary);global_.open(root+"/output/local_cumulative.bin",std::ios::binary);
  std::ofstream meta(root+"/output/local_cells.csv");meta<<"record,cell\n";for(int j=0;j<m_;++j)meta<<j<<','<<ids[j]<<'\n';
 }
 void begin(Field& h,GC::cuFvMappedField<Vector,GC::on_cell>& hu){if(on_)sgdiag::initial<<<128,128>>>(n_,h.data.dev_ptr(),hu.data.dev_ptr(),h.mesh->cell_volumes.dev_ptr(),*s_);}
 void finish(double t,double dt){if(!on_)return;
  last_=t+dt;
  sgdiag::accumulate<<<128,128>>>(n_,*s_,dt,sums_);bool keep=false;for(auto w:windows_)keep=keep||(t>=w.first&&t<=w.second);
  write_face_buffers(t,dt);
  keep=keep||std::abs(t/900.-std::round(t/900.))<1e-9;
  if(keep){sgdiag::gather<<<128,128>>>(m_,ids_,*s_,packed_);checkCuda(cudaMemcpy(host_.data(),packed_,host_.size()*sizeof(double),cudaMemcpyDeviceToHost));
    detail_.write((char*)&t,8);detail_.write((char*)&dt,8);detail_.write((char*)host_.data(),host_.size()*8);}
  if(std::abs((t+dt)/900.-std::round((t+dt)/900.))<1e-9)write_global();
 }
 void write_global(){std::vector<double> a(6*n_);checkCuda(cudaMemcpy(a.data(),sums_,a.size()*8,cudaMemcpyDeviceToHost));global_.write((char*)&last_,8);global_.write((char*)a.data(),a.size()*8);global_.flush();detail_.flush();written_=last_;}
 ~SGSLocalAudit(){if(on_&&last_>=0&&last_!=written_)write_global();for(void* p:{(void*)ids_,(void*)faces_,(void*)cells_,(void*)sums_,(void*)packed_})if(p)cudaFree(p);}
};

// Counterfactual cumulative volumes. Only normal prescribed source flux changes;
// the rigid outline, source mask, rainfall and all numerical updates stay fixed.
// 反事实累计水量仅改变规定的法向源通量；刚性边界、源区掩膜、降雨及数值更新均固定。
class CumulativeInflowReplay {
 struct Face{int boundary,source,face,cell;double width;};std::vector<Face> faces_;
 std::vector<double> times_,v1_,v2_;double widths_[3]={0,0,0};
 int source_mask_=3;
 double applied_[3]={0,0,0};std::ofstream audit_;
 double value(const std::vector<double>& v,double t){if(t<times_.front()-1e-8||t>times_.back()+1e-8)throw std::runtime_error("Replay time outside history");
  auto it=std::upper_bound(times_.begin(),times_.end(),t);if(it==times_.begin())return v.front();if(it==times_.end())return v.back();int i=int(it-times_.begin());double a=(t-times_[i-1])/(times_[i]-times_[i-1]);return v[i-1]+a*(v[i]-v[i-1]);}
public:
 CumulativeInflowReplay(GC::cuFvMappedField<GC::Scalar,GC::on_cell>& h,GC::cuFvMappedField<GC::Vector,GC::on_cell>& hu,const std::string& root="."){
  std::ifstream in(root+"/input/audit_inflow_cumulative.dat");if(!in.good())return;double t,a,b;while(in>>t>>a>>b){times_.push_back(t);v1_.push_back(a);v2_.push_back(b);}
  std::ifstream mask(root+"/input/audit_inflow_sources.dat");if(mask.good())mask>>source_mask_;
  if(times_.size()<2)throw std::runtime_error("Invalid cumulative replay");for(size_t j=1;j<times_.size();++j)if(times_[j]<=times_[j-1])throw std::runtime_error("Non-increasing replay time");
  auto n=h.data.size(),stride=h.mesh->cell_neighbours.length();std::vector<GC::ShortDualHandle> nb(4*stride);std::vector<GC::ShortTripleFlag> bc(hu.boundary.size());std::vector<GC::Scalar> area(n);
  checkCuda(cudaMemcpy(nb.data(),h.mesh->cell_neighbours.dev_ptr(),nb.size()*sizeof(nb[0]),cudaMemcpyDeviceToHost));checkCuda(cudaMemcpy(bc.data(),hu.boundary.dev_ptr(),bc.size()*sizeof(bc[0]),cudaMemcpyDeviceToHost));checkCuda(cudaMemcpy(area.data(),h.mesh->cell_volumes.dev_ptr(),n*sizeof(area[0]),cudaMemcpyDeviceToHost));
  for(unsigned j=0;j<n;++j)for(int k=0;k<4;++k)if(nb[k*stride+j].is_boundary()){int id=nb[k*stride+j].get_global_id(),s=bc[id].getz();if(bc[id].getx()==3&&(s==1||s==2)){double w=std::sqrt(area[j]);faces_.push_back({id,s,k,int(j),w});widths_[s]+=w;}}
  if(widths_[1]<=0||widths_[2]<=0)throw std::runtime_error("Missing external replay source");
  audit_.open(root+"/output/replay_budget.csv");audit_<<std::setprecision(17)<<"time_s,source,target_cumulative_m3,applied_cumulative_m3,unrealized_outflow_m3\n";
 }
 void apply(double t,double dt,GC::cuFvMappedField<GC::Vector,GC::on_cell>& hu){if(times_.empty())return;
  // If positivity protection could not remove a requested old backflow, carry
  // its volume forward. Never bypass the safe solver's draining factor.
  // 正性保护若阻止了旧过程中的回流，未实现的水量延后结算，不绕过供水限制因子。
  double q[3]={0,(value(v1_,t+dt)-applied_[1])/dt,(value(v2_,t+dt)-applied_[2])/dt};
  std::vector<GC::Vector> b(hu.boundary_value.size());checkCuda(cudaMemcpy(b.data(),hu.boundary_value.dev_ptr(),b.size()*sizeof(b[0]),cudaMemcpyDeviceToHost));
  for(auto f:faces_){if(!(source_mask_&(1<<(f.source-1))))continue;double x=q[f.source]/widths_[f.source];if(f.face==0)b[f.boundary].y=x;if(f.face==1)b[f.boundary].x=-x;if(f.face==2)b[f.boundary].y=-x;if(f.face==3)b[f.boundary].x=x;}
  checkCuda(cudaMemcpy(hu.boundary_value.dev_ptr(),b.data(),b.size()*sizeof(b[0]),cudaMemcpyHostToDevice));
 }
 void observe(double t,double dt,GC::SGS_Data& s){if(times_.empty())return;
  double delta[3]={0,0,0};for(auto f:faces_){GC::Scalar q;checkCuda(cudaMemcpy(&q,s.audit_face_flux+4*f.cell+f.face,sizeof(q),cudaMemcpyDeviceToHost));delta[f.source]-=q*dt;}
  for(int j=1;j<=2;++j)if(source_mask_&(1<<(j-1))){applied_[j]+=delta[j];double target=value(j==1?v1_:v2_,t+dt);audit_<<t+dt<<','<<j<<','<<target<<','<<applied_[j]<<','<<applied_[j]-target<<'\n';}
 }
};
inline void readAuditState(GC::cuFvMappedField<GC::Scalar,GC::on_cell>& h,GC::cuFvMappedField<GC::Vector,GC::on_cell>& hu,const std::string& root="."){
 std::ifstream in(root+"/input/audit_state.bin",std::ios::binary);if(!in.good())return;
 std::vector<double> a(3*h.data.size());in.read((char*)a.data(),a.size()*sizeof(double));
 if(!in||in.peek()!=std::ifstream::traits_type::eof())throw std::runtime_error("Invalid same-state snapshot length");
 std::vector<GC::Scalar> depth(h.data.size());std::vector<GC::Vector> momentum(h.data.size());
 for(size_t j=0;j<depth.size();++j){if(!std::isfinite(a[3*j])||a[3*j]<0||!std::isfinite(a[3*j+1])||!std::isfinite(a[3*j+2]))throw std::runtime_error("Invalid same-state values");depth[j]=a[3*j];momentum[j]=GC::Vector(a[3*j+1],a[3*j+2]);}
 checkCuda(cudaMemcpy(h.data.dev_ptr(),depth.data(),depth.size()*sizeof(depth[0]),cudaMemcpyHostToDevice));checkCuda(cudaMemcpy(hu.data.dev_ptr(),momentum.data(),momentum.size()*sizeof(momentum[0]),cudaMemcpyHostToDevice));
}
#endif
