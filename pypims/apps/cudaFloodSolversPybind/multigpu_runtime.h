#ifndef PYPIMS_MULTIGPU_RUNTIME_H
#define PYPIMS_MULTIGPU_RUNTIME_H
#include <condition_variable>
#include <mutex>
#include <map>
#include <set>
#include <memory>
#include <fstream>
#include <iomanip>
#include <exception>
#include <cstdlib>
#include <algorithm>

// One process, one worker per logical CUDA device. All state belongs to one run.
// 单进程，每个逻辑 CUDA 设备一个工作线程；全部运行状态由本次调用独立持有。
namespace sgmulti {
using namespace GC;

class Barrier {
  std::mutex mutex_;
  std::condition_variable ready_;
  unsigned total_, waiting_=0, generation_=0;
  std::exception_ptr failure_;
public:
  explicit Barrier(unsigned total):total_(total){}
  void wait(){
    std::unique_lock<std::mutex> lock(mutex_);
    if(failure_)std::rethrow_exception(failure_);
    const unsigned old=generation_;
    if(++waiting_==total_){waiting_=0;++generation_;ready_.notify_all();return;}
    ready_.wait(lock,[&]{return generation_!=old||failure_;});
    if(failure_)std::rethrow_exception(failure_);
  }
  void abort(std::exception_ptr error){
    std::lock_guard<std::mutex> lock(mutex_);
    if(!failure_)failure_=error;
    ready_.notify_all();
  }
  void rethrow(){std::lock_guard<std::mutex> lock(mutex_);if(failure_)std::rethrow_exception(failure_);}
};

struct Partition {
  int device;
  std::vector<int> global,owner;
};
struct Face {int a,i,fa,b,j,fb;};
struct Plan {
  int cells=0;
  std::vector<Partition> partitions;
  std::vector<Face> faces;
  explicit Plan(const std::string& filename){
    std::ifstream in(filename);std::string magic;int n=0,nf=0;
    if(!(in>>magic>>n>>cells>>nf)||magic!="PYPIMS_PARTITIONS_V1"||n<1||cells<1||nf<0)
      throw std::runtime_error("Invalid N-GPU partition protocol");
    int devices=0;checkCuda(cudaGetDeviceCount(&devices));
    if(n>devices)throw std::runtime_error("Partition count exceeds allocated visible CUDA devices");
    std::set<int> used;partitions.resize(n);
    std::vector<int> physical(cells,0);
    for(int rank=0;rank<n;++rank){
      int id,count;auto& p=partitions[rank];
      if(!(in>>id>>p.device>>count)||id!=rank||count<1||p.device<0||p.device>=devices||!used.insert(p.device).second)
        throw std::runtime_error("Invalid partition/device assignment");
      p.global.resize(count);p.owner.resize(count);
      for(int j=0;j<count;++j){
        if(!(in>>p.global[j]>>p.owner[j])||p.global[j]<0||p.global[j]>=cells||p.owner[j]<0||p.owner[j]>=n||
           (j&&p.global[j]<=p.global[j-1]))throw std::runtime_error("Invalid explicit global/local cell map");
        if(p.owner[j]==rank)++physical[p.global[j]];
      }
    }
    for(int v:physical)if(v!=1)throw std::runtime_error("Physical cell has no unique owner");
    faces.resize(nf);
    for(auto& f:faces){
      if(!(in>>f.a>>f.i>>f.fa>>f.b>>f.j>>f.fb)||f.a<0||f.b<0||f.a>=n||f.b>=n||f.a==f.b||
         f.i<0||f.j<0||f.i>=int(partitions[f.a].global.size())||f.j>=int(partitions[f.b].global.size())||
         f.fa!=2||f.fb!=0||partitions[f.a].owner[f.i]!=f.a||partitions[f.b].owner[f.j]!=f.b||
         partitions[f.a].global[f.i]>=partitions[f.b].global[f.j])throw std::runtime_error("Invalid shared-face ownership");
    }
    std::string extra;if(in>>extra)throw std::runtime_error("Trailing partition protocol data");
  }
};

// Resources are freed on their owning device, including exceptional exits.
// 正常或异常退出均在所属设备释放资源，不保留跨次调用的纹理或数组。
struct Resources {
  std::vector<cudaArray*> arrays;
  std::vector<cudaTextureObject_t> textures;
  std::vector<void*> pointers;
  std::vector<cudaEvent_t> events;
  ~Resources(){
    for(auto p:events)cudaEventDestroy(p);
    for(auto p:textures)cudaDestroyTextureObject(p);
    for(auto p:arrays)cudaFreeArray(p);
    for(auto p:pointers)cudaFree(p);
  }
};

struct Link {
  int source,target,source_device,target_device;
  std::vector<int> state_from,state_to,face_from,face_to;
  int *d_state_from=nullptr,*d_state_to=nullptr,*d_face_from=nullptr,*d_face_to=nullptr;
  Scalar *send=nullptr,*receive=nullptr,*host=nullptr;
  size_t capacity=0;
  bool peer=false;
  bool enabled_by_run=false;
  Link(int a,int b,int da,int db):source(a),target(b),source_device(da),target_device(db){}
  ~Link(){
    cudaSetDevice(source_device);cudaFree(d_state_from);cudaFree(d_face_from);cudaFree(send);
    if(host)cudaFreeHost(host);
    cudaSetDevice(target_device);cudaFree(d_state_to);cudaFree(d_face_to);cudaFree(receive);
    if(enabled_by_run)cudaDeviceDisablePeerAccess(source_device);
  }
  static void indices(const std::vector<int>& values,int*& device){
    if(values.empty())return;
    checkCuda(cudaMalloc(&device,values.size()*sizeof(int)));
    checkCuda(cudaMemcpy(device,values.data(),values.size()*sizeof(int),cudaMemcpyHostToDevice));
  }
  void initialize(int rank,bool force_host){
    const size_t length=std::max(3*state_from.size(),4*face_from.size());
    if(rank==source){
      capacity=length;
      indices(state_from,d_state_from);indices(face_from,d_face_from);
      if(length){
        checkCuda(cudaMalloc(&send,length*sizeof(Scalar)));
      }
    }
    if(rank==target){
      indices(state_to,d_state_to);indices(face_to,d_face_to);
      if(length)checkCuda(cudaMalloc(&receive,length*sizeof(Scalar)));
      int possible=0;checkCuda(cudaDeviceCanAccessPeer(&possible,target_device,source_device));peer=possible&&!force_host;
      if(peer){
        cudaError_t result=cudaDeviceEnablePeerAccess(source_device,0);
        if(result==cudaSuccess)enabled_by_run=true;
        else if(result==cudaErrorPeerAccessAlreadyEnabled)cudaGetLastError();
        else if(result==cudaErrorPeerAccessUnsupported||result==cudaErrorTooManyPeers){peer=false;cudaGetLastError();}
        else checkCuda(result);
      }
    }
  }
};

// mode 0: h,hUx,hUy; mode 1: donor factor; mode 2: Q,Fx,Fy,wet width.
// 模式 0：守恒状态；模式 1：供水限制因子；模式 2：质量通量、动量通量及湿宽。
__global__ void pack(int n,const int* ids,Scalar* buffer,int mode,Scalar* h,Vector* hu,SGS_Data s){
  for(int k=blockIdx.x*blockDim.x+threadIdx.x;k<n;k+=blockDim.x*gridDim.x){
    int j=ids[k];
    if(mode==0){buffer[3*k]=h[j];buffer[3*k+1]=hu[j].x;buffer[3*k+2]=hu[j].y;}
    else if(mode==1)buffer[k]=s.draining_factor[j];
    else{buffer[4*k]=s.audit_face_flux[j];buffer[4*k+1]=s.riemann_face_momentum[j].x;
         buffer[4*k+2]=s.riemann_face_momentum[j].y;buffer[4*k+3]=s.face_wet_width[j];}
  }
}
__global__ void unpack(int n,const int* ids,const Scalar* buffer,int mode,Scalar* h,Vector* hu,SGS_Data s){
  for(int k=blockIdx.x*blockDim.x+threadIdx.x;k<n;k+=blockDim.x*gridDim.x){
    int j=ids[k];
    if(mode==0){h[j]=buffer[3*k];hu[j]=Vector(buffer[3*k+1],buffer[3*k+2]);}
    else if(mode==1)s.draining_factor[j]=buffer[k];
    else{
      if(s.use_sgs){
        sgs_receive_face(s,j,buffer[4*k],buffer[4*k+1],buffer[4*k+2],buffer[4*k+3]);
        continue;
      }
      // Reverse only the shared Riemann flux, retaining this side's bed term.
      // 仅反向共享 Riemann 通量，保留接收侧自身的床面修正。
      s.audit_face_flux[j]=-buffer[4*k];
      s.riemann_face_momentum[j]=Vector(-buffer[4*k+1],-buffer[4*k+2]);
      s.face_wet_width[j]=buffer[4*k+3];
      s.balanced_face_momentum[j]=(s.riemann_face_momentum[j]+s.bed_face_momentum[j])*s.face_wet_width[j];
      if(s.audit_local_faces){
        s.audit_local_faces[24*j+9]=s.audit_face_flux[j];s.audit_local_faces[24*j+10]=s.audit_face_flux[j];
        s.audit_local_faces[24*j+12]=s.riemann_face_momentum[j].x*s.face_wet_width[j];
        s.audit_local_faces[24*j+13]=s.riemann_face_momentum[j].y*s.face_wet_width[j];
      }
    }
  }
}

class Runtime {
  Barrier barrier_;
  std::vector<Scalar> candidates_;
  Scalar minimum_=0;
  std::vector<std::unique_ptr<Link>> links_;
  bool force_host_;
public:
  Plan plan;
  explicit Runtime(const std::string& filename):barrier_(count(filename)),candidates_(count(filename)),
    force_host_(std::getenv("PYPIMS_FORCE_HOST_TRANSFER")&&std::string(std::getenv("PYPIMS_FORCE_HOST_TRANSFER"))=="1"),plan(filename){
    std::vector<std::map<int,int>> owned(plan.partitions.size());
    for(size_t r=0;r<owned.size();++r){auto& p=plan.partitions[r];for(size_t j=0;j<p.global.size();++j)if(p.owner[j]==int(r))owned[r][p.global[j]]=j;}
    auto link=[&](int a,int b)->Link&{
      for(auto& v:links_)if(v->source==a&&v->target==b)return *v;
      links_.emplace_back(new Link(a,b,plan.partitions[a].device,plan.partitions[b].device));return *links_.back();
    };
    for(size_t r=0;r<owned.size();++r){auto& p=plan.partitions[r];for(size_t j=0;j<p.global.size();++j)if(p.owner[j]!=int(r)){
      int a=p.owner[j];auto it=owned[a].find(p.global[j]);if(it==owned[a].end())throw std::runtime_error("Missing halo owner");
      auto& v=link(a,r);v.state_from.push_back(it->second);v.state_to.push_back(j);
    }}
    for(const auto& f:plan.faces){auto& v=link(f.a,f.b);v.face_from.push_back(4*f.i+f.fa);v.face_to.push_back(4*f.j+f.fb);}
  }
  static int count(const std::string& filename){std::ifstream f(filename);std::string s;int n;if(!(f>>s>>n)||n<1)throw std::runtime_error("Missing partition protocol");return n;}
  void abort(std::exception_ptr e){barrier_.abort(e);}
  void rethrow(){barrier_.rethrow();}
  void wait(){barrier_.wait();}
  void initialize(int rank,size_t cells){
    if(plan.partitions[rank].global.size()!=cells)throw std::runtime_error("Partition mesh size differs from protocol");
    for(auto& p:links_)p->initialize(rank,force_host_);
    barrier_.wait();
    for(auto& p:links_)if(p->source==rank&&!p->peer&&p->capacity)
      checkCuda(cudaHostAlloc(&p->host,p->capacity*sizeof(Scalar),cudaHostAllocPortable));
    barrier_.wait();
    // Failures never leave peers waiting indefinitely; the worker catches and aborts.
    // 任一线程失败均通知并解除其他线程的等待。
    const char* fail=std::getenv("PYPIMS_TEST_FAIL_RANK");
    if(fail&&std::stoi(fail)==rank)throw std::runtime_error("Injected partition failure after communication initialization");
    barrier_.wait();
  }
  Scalar minimum(int rank,Scalar value){
    candidates_[rank]=value;barrier_.wait();
    if(rank==0)minimum_=*std::min_element(candidates_.begin(),candidates_.end());
    barrier_.wait();Scalar result=minimum_;barrier_.wait();return result;
  }
  void exchange(int rank,int mode,Scalar* h,Vector* hu,SGS_Data s){
    for(auto& p:links_)if(p->source==rank){
      int n=mode==2?p->face_from.size():p->state_from.size();if(!n)continue;
      pack<<<(n+127)/128,128>>>(n,mode==2?p->d_face_from:p->d_state_from,p->send,mode,h,hu,s);
      checkCuda(cudaGetLastError());
      size_t bytes=n*(mode==0?3:mode==1?1:4)*sizeof(Scalar);
      if(!p->peer)checkCuda(cudaMemcpy(p->host,p->send,bytes,cudaMemcpyDeviceToHost));
    }
    checkCuda(cudaDeviceSynchronize());barrier_.wait();
    for(auto& p:links_)if(p->target==rank){
      int n=mode==2?p->face_to.size():p->state_to.size();if(!n)continue;
      size_t bytes=n*(mode==0?3:mode==1?1:4)*sizeof(Scalar);
      if(p->peer)checkCuda(cudaMemcpyPeer(p->receive,p->target_device,p->send,p->source_device,bytes));
      else checkCuda(cudaMemcpy(p->receive,p->host,bytes,cudaMemcpyHostToDevice));
      unpack<<<(n+127)/128,128>>>(n,mode==2?p->d_face_to:p->d_state_to,p->receive,mode,h,hu,s);
      checkCuda(cudaGetLastError());
    }
    checkCuda(cudaDeviceSynchronize());barrier_.wait();
  }
  void report(const std::string& folder){
    std::ofstream f(folder+"/output/communication.csv");
    f<<"source_rank,target_rank,source_device,target_device,state_cells,owned_faces,backend\n";
    for(auto& p:links_)f<<p->source<<','<<p->target<<','<<p->source_device<<','<<p->target_device<<','<<p->state_from.size()<<','<<p->face_from.size()<<','<<(p->peer?"cuda_peer":"pinned_host")<<'\n';
  }
};
}
#endif
