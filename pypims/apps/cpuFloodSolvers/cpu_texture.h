#pragma once
#include <cstdint>
#include <cstring>
#include <cmath>
#include <algorithm>
namespace sgcpu {
// Compatibility model measured independently with CUDA texture probes.
// 通过独立 CUDA 纹理探针测得的兼容模型；验收记录与求解器公式分开保存。
// Active mantissas align to 28 bits, truncate before weighting, then round
// halfway results away from zero. Zero-weight texels do not affect alignment.
// 非零权重样本先对齐至 28 位并截断，最终半值向远离零方向舍入；
// 零权重样本不参与对齐。此函数只用于 CPU，不改变冻结的 GPU 查表。
inline float texture_blend(float a,float b,unsigned weight){
 // Texture hardware flushes subnormal operands and results to signed zero.
 // 纹理硬件将非正规输入及结果清零，并保留符号。
 if(std::fpclassify(a)==FP_SUBNORMAL)a=std::copysign(0.f,a);
 if(std::fpclassify(b)==FP_SUBNORMAL)b=std::copysign(0.f,b);
 if(weight&&weight<256&&a==0.f&&b==0.f)return std::signbit(a)&&std::signbit(b)?-0.f:0.f;
 if(!weight || a==b)return a;
 if(weight==256)return b;
 uint32_t ua,ub;std::memcpy(&ua,&a,4);std::memcpy(&ub,&b,4);
 unsigned ea=(ua>>23)&255,eb=(ub>>23)&255,ex=std::max(ea,eb);
 auto aligned=[&](uint32_t bits,unsigned e)->int64_t {
  uint64_t m=e?(((bits&0x7fffff)|0x800000)<<4):0;
  unsigned shift=ex-e;m=shift>=64?0:m>>shift;
  return bits>>31?-int64_t(m):int64_t(m);
 };
 int64_t sum=aligned(ua,ea)*(256-weight)+aligned(ub,eb)*weight;
 if(!sum)return 0.f;
 uint64_t m=sum<0?uint64_t(-sum):uint64_t(sum),v=m;unsigned bits=0;
 while(v){++bits;v>>=1;}
 unsigned shift=bits>24?bits-24:0;
 if(shift)m=(m+(uint64_t(1)<<(shift-1)))>>shift;
 float answer=std::ldexp(float(m),int(ex)-162+int(shift));
 if(std::fpclassify(answer)==FP_SUBNORMAL)answer=0.f;
 return sum<0?-answer:answer;
}
}
