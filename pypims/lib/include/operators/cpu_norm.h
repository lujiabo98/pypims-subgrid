#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>

// Host-only arithmetic compatibility for the frozen CUDA v9 norm.
// 冻结 CUDA v9 模长的纯主机算术兼容层，不依赖 CUDA 编译或运行库。
namespace GC { namespace cpu_math {
namespace detail {
#include "cpu_norm_seeds.h"
inline unsigned popcount(uint32_t x) {
    // Portable exact integer population count; no CPU instruction-set requirement.
    // 可移植的精确整数位计数，不要求特定 CPU 指令集。
    x-=(x>>1)&0x55555555u;
    x=(x&0x33333333u)+((x>>2)&0x33333333u);
    return (((x+(x>>4))&0x0f0f0f0fu)*0x01010101u)>>24;
}
inline uint64_t bits(double x) { uint64_t b;std::memcpy(&b,&x,8);return b; }
inline double value(uint64_t b) { double x;std::memcpy(&x,&b,8);return x; }
inline double multiply(double a,double b) { volatile double x=a*b;return x; }
inline double inverse_root_seed(double x) {
    const uint32_t high=uint32_t(bits(x)>>32),exponent=high>>20,fraction=high&0xfffffu;
    const unsigned parity=(exponent+1)&1,index=parity*(1u<<20)+fraction;
    const unsigned block=index>>5,offset=index&31;
    const uint32_t mask=0xffffffffu>>(31-offset);
    const uint32_t seed=norm_seed_bases[block]-popcount(norm_seed_deltas[block]&mask)
        -unsigned(index>=1 && index<32);
    const int result=int(seed>>20)-(int(exponent)-1023-int(parity))/2;
    return value(uint64_t((uint32_t(result)<<20)|(seed&0xfffffu))<<32);
}
}
inline double hypot(double x,double y) {
    using namespace detail;
    const uint64_t a=bits(x)&0x7fffffffffffffffULL,b=bits(y)&0x7fffffffffffffffULL;
    const uint64_t lower_bits=std::min(a,b),upper_bits=std::max(a,b);
    const double lo=value(lower_bits),hi=value(upper_bits);
    // Infinity dominates NaN under hypot semantics; solver states are finite.
    // hypot 语义下无穷大优先于 NaN；求解器状态仍要求为有限值。
    if(a==0x7ff0000000000000ULL || b==0x7ff0000000000000ULL)return value(0x7ff0000000000000ULL);
    if((upper_bits>>52)==2047)return hi;
    if(lo==0.)return hi;
    const unsigned block=unsigned(upper_bits>>52)&~3u;
    const double scale=value(uint64_t(2045-block)<<52),undo=value(uint64_t(block+1)<<52);
    const double u=multiply(lo,scale),v=multiply(hi,scale);
    const double sum=std::fma(v,v,multiply(u,u));
    const double seed=inverse_root_seed(sum);
    // 1/2 and 3/8 are binomial coefficients, not fitted corrections.
    // 1/2、3/8 为二项展开系数，并非拟合修正量；每次舍入顺序显式固定。
    const double residual=std::fma(sum,-multiply(seed,seed),1.);
    const double correction=std::fma(residual,.375,.5);
    const double refined=std::fma(correction,multiply(residual,seed),seed);
    return multiply(undo,multiply(sum,refined));
}
}}
