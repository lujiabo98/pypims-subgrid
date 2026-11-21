#include "cpu_math_oracle.h"
#include <cuda_runtime.h>
#include <cmath>
#include <stdexcept>

namespace sgcpu { namespace math_audit {
struct Device {int ordinal=0;size_t capacity=0;Request* input=nullptr;double* output=nullptr;};
namespace {
void check(cudaError_t e){if(e!=cudaSuccess)throw std::runtime_error(std::string("Math audit CUDA: ")+cudaGetErrorString(e));}
struct Selection {
 int previous=0;
 explicit Selection(int ordinal){check(cudaGetDevice(&previous));check(cudaSetDevice(ordinal));}
 ~Selection(){cudaSetDevice(previous);}
};
__global__ void evaluate(const Request* input,double* output,size_t count){
 for(size_t i=blockIdx.x*blockDim.x+threadIdx.x;i<count;i+=size_t(blockDim.x)*gridDim.x){
  const Request r=input[i];
  // Use frozen expressions and exponents, not a fitted rounding adjustment.
  // 使用冻结表达式及指数，不使用拟合的舍入修正。
  output[i]=r.kind==0?pow(r.x,2.0):r.kind==1?pow(r.x,-4.0/3.0):hypot(r.x,r.y);
 }
}
}
Device* device_create(int ordinal){int count=0;check(cudaGetDeviceCount(&count));if(ordinal>=count)throw std::runtime_error("Math audit logical GPU is unavailable");auto* d=new Device;d->ordinal=ordinal;return d;}
void device_evaluate(Device* d,const Request* input,double* output,size_t n){
 if(!n)return;Selection selected(d->ordinal);
 if(n>d->capacity){
  if(d->input){check(cudaFree(d->input));d->input=nullptr;}if(d->output){check(cudaFree(d->output));d->output=nullptr;}d->capacity=0;
  check(cudaMalloc(reinterpret_cast<void**>(&d->input),n*sizeof(Request)));
  check(cudaMalloc(reinterpret_cast<void**>(&d->output),n*sizeof(double)));d->capacity=n;
 }
 check(cudaMemcpy(d->input,input,n*sizeof(Request),cudaMemcpyHostToDevice));
 evaluate<<<256,256>>>(d->input,d->output,n);check(cudaGetLastError());
 check(cudaMemcpy(output,d->output,n*sizeof(double),cudaMemcpyDeviceToHost));
}
void device_destroy(Device* d)noexcept{
 if(!d)return;int previous=0;cudaGetDevice(&previous);cudaSetDevice(d->ordinal);cudaFree(d->input);cudaFree(d->output);cudaSetDevice(previous);delete d;
}
}}
