#pragma once
#include <fstream>
#include <iomanip>
#include <vector>
#include <cmath>
#include <stdexcept>

// Read actual production buffers around one limited-flux update; no recomputation.
// 读取一次实际限流更新前后的生产缓冲区，不重新计算通量或修改状态。
class SGSUpdateAudit {
 bool enabled_=false,written_=false,pending_=false;
 double requested_=0,t_=0,dt_=0;std::string root_;
 std::vector<double> cells_,faces_;
 template<class T> static std::vector<T> read(const T* source,size_t n){
  std::vector<T> values(n);checkCuda(cudaMemcpy(values.data(),source,n*sizeof(T),cudaMemcpyDeviceToHost));return values;
 }
public:
 SGSUpdateAudit(const std::string& root,bool valid):root_(root){
  std::ifstream input(root+"/input/audit_update_buffers.dat");if(!input)return;
  std::string extra;if(!(input>>requested_)||!std::isfinite(requested_)||(input>>extra)||!valid)
   throw std::runtime_error("Update-buffer audit requires a finite time and single-GPU SGS");
  enabled_=true;
 }
 void begin(double t,double dt,GC::cuFvMappedField<GC::Scalar,GC::on_cell>& h,
            GC::cuFvMappedField<GC::Vector,GC::on_cell>& q,GC::SGS_Data s){
  if(!enabled_||written_||t<requested_||dt<=0)return;
  t_=t;dt_=dt;const size_t n=h.data.size();
  const auto depth=read(h.data.dev_ptr(),n),area=read(h.mesh->cell_volumes.dev_ptr(),n),factor=read(s.draining_factor,n),raw=read(s.audit_face_flux,4*n);
  const auto momentum=read(q.data.dev_ptr(),n),balanced=read(s.balanced_face_momentum,4*n);
  const size_t stride=h.mesh->cell_neighbours.length();const auto neighbours=read(h.mesh->cell_neighbours.dev_ptr(),4*stride);
  cells_.resize(8*n);faces_.resize(20*n);
  for(size_t j=0;j<n;++j){double* c=&cells_[8*j];c[0]=depth[j];c[1]=momentum[j].x;c[2]=momentum[j].y;c[3]=area[j];c[4]=factor[j];
   for(unsigned k=0;k<4;++k){size_t f=4*j+k;double* v=&faces_[5*f];auto nb=neighbours[k*stride+j];
    v[0]=raw[f];v[2]=balanced[f].x;v[3]=balanced[f].y;
    v[4]=raw[f]>0?factor[j]:(nb.is_boundary()?1.:factor[nb.get_global_id()]);
   }
  }pending_=true;
 }
 void finish(GC::cuFvMappedField<GC::Scalar,GC::on_cell>& dh,
             GC::cuFvMappedField<GC::Vector,GC::on_cell>& dq,GC::SGS_Data s){
  if(!pending_)return;const size_t n=cells_.size()/8;
  const auto depth=read(dh.data.dev_ptr(),n),limited=read(s.audit_face_flux,4*n);const auto momentum=read(dq.data.dev_ptr(),n);
  for(size_t j=0;j<n;++j){cells_[8*j+5]=depth[j];cells_[8*j+6]=momentum[j].x;cells_[8*j+7]=momentum[j].y;}
  for(size_t f=0;f<4*n;++f)faces_[5*f+1]=limited[f];
  std::ofstream out(root_+"/output/update_buffers.bin",std::ios::binary);
  out.write(reinterpret_cast<char*>(&t_),8);out.write(reinterpret_cast<char*>(&dt_),8);
  out.write(reinterpret_cast<char*>(cells_.data()),cells_.size()*8);out.write(reinterpret_cast<char*>(faces_.data()),faces_.size()*8);
  if(!out)throw std::runtime_error("Cannot write update buffers");
  std::ofstream meta(root_+"/output/update_buffers.json");
  meta<<std::setprecision(17)<<"{\"schema\":\"pypims-update-buffers-v1\",\"cells\":"<<n<<",\"time_s\":"<<t_<<",\"dt_s\":"<<dt_
      <<",\"cell_columns\":[\"h\",\"hUx\",\"hUy\",\"area\",\"theta\",\"dh\",\"dqx\",\"dqy\"],\"face_columns\":[\"raw_mass\",\"limited_mass\",\"balanced_x\",\"balanced_y\",\"factor\"]}\n";
  if(!meta)throw std::runtime_error("Cannot write update-buffer metadata");pending_=false;written_=true;
 }
};
