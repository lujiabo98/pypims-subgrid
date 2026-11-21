#include "cpu_math_oracle.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <stdexcept>
#include <vector>

namespace sgcpu { namespace math_audit {
namespace {
struct Context {
 int mask=0,mode=0;
 size_t cursor=0;
 std::vector<Request> requests;
 std::vector<double> host,values;
 unsigned long long calls[3]={},changed[3]={},phases=0;
 double maximum[3]={};
};
thread_local Context* active=nullptr;
bool same(double a,double b){return std::memcmp(&a,&b,sizeof(double))==0;}
void require(bool ok,const char* text){if(!ok)throw std::runtime_error(text);}
}
struct Session::Impl {
 Context context;
 int ordinal=0;
 bool gpu=false;
 Device* device=nullptr;
 ~Impl(){if(active==&context)active=nullptr;device_destroy(device);}
};
double sample(int kind,double x,double y,double fallback){
 Context* c=active;
 if(!c||!c->mode||!(c->mask&(1<<kind)))return fallback;
 if(c->mode==1){c->requests.push_back(Request{kind,x,y});c->host.push_back(fallback);return fallback;}
 require(c->cursor<c->requests.size(),"Math audit replay has extra calls");
 const size_t i=c->cursor++;const auto& r=c->requests[i];
 require(r.kind==kind&&same(r.x,x)&&same(r.y,y)&&same(c->host[i],fallback),"Math audit replay changed arguments or host evaluation");
 return c->values[i];
}
Session::Session(const std::string& root,int threads){
 std::ifstream input(root+"/input/audit_cuda_math.dat");if(!input)return;
 require(threads==1,"Math audit requires one CPU thread");
 require(!active,"Nested math audit is not supported");
 impl_.reset(new Impl);int gpu=0;std::string extra;
 require(bool(input>>impl_->context.mask>>impl_->ordinal>>gpu)&&!(input>>extra),"Invalid audit_cuda_math.dat");
 require(impl_->context.mask>0&&impl_->context.mask<=7&&impl_->ordinal>=0&&(gpu==0||gpu==1),"Invalid math audit mask/device/mode");
 impl_->gpu=gpu!=0;if(impl_->gpu)impl_->device=device_create(impl_->ordinal);
 active=&impl_->context;
}
Session::~Session()=default;
bool Session::enabled()const{return bool(impl_);}
void Session::collect(){
 auto& c=impl_->context;require(c.mode==0,"Math audit phase overlaps");c.requests.clear();c.host.clear();c.values.clear();c.cursor=0;c.mode=1;
}
void Session::replay(){
 auto& c=impl_->context;require(c.mode==1,"Math audit replay before collection");c.values=c.host;
 if(impl_->gpu)device_evaluate(impl_->device,c.requests.data(),c.values.data(),c.values.size());
 for(size_t i=0;i<c.requests.size();++i){int k=c.requests[i].kind;++c.calls[k];if(!same(c.values[i],c.host[i]))++c.changed[k];
  require(std::isfinite(c.values[i])&&std::isfinite(c.host[i]),"Nonfinite math audit function result");
  c.maximum[k]=std::max(c.maximum[k],std::abs(c.values[i]-c.host[i])/(1+std::abs(c.host[i])));
 }c.mode=2;
}
void Session::finish(){auto& c=impl_->context;require(c.mode==2&&c.cursor==c.requests.size(),"Math audit replay omitted calls");c.mode=0;++c.phases;}
void Session::receipt(const std::string& root){
 if(!impl_)return;const auto& c=impl_->context;require(!c.mode,"Unfinished math audit phase");
 std::ofstream f(root+"/output/math_audit.json");require(bool(f),"Cannot save math audit receipt");f<<std::setprecision(17);
 f<<"{\"audit_only\":true,\"cpu_only_acceptance\":false,\"gpu_substitution\":"<<(impl_->gpu?"true":"false")<<",\"mask\":"<<c.mask<<",\"logical_device\":"<<impl_->ordinal<<",\"phases\":"<<c.phases<<",\"functions\":[";
 for(int k=0;k<3;++k){if(k)f<<',';f<<"{\"name\":\""<<(k==0?"hllc_pow_square":k==1?"friction_pow_radius":"friction_hypot")<<"\",\"calls\":"<<c.calls[k]<<",\"different_host_device\":"<<c.changed[k]<<",\"maximum_normalized_difference\":"<<c.maximum[k]<<'}';}f<<"]}\n";
}
}}
