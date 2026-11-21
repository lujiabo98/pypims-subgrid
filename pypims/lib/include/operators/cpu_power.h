#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
// Host arithmetic compatibility for the two frozen CUDA v9 power evaluations.
// 冻结 CUDA v9 两处幂函数的主机算术兼容实现，不依赖 CUDA 编译或运行库。
// Validated exponents: 2 and the binary64 expression -4.0/3.0 only.
// 仅用于指数 2 和 binary64 表达式 -4.0/3.0，不作为通用 pow 替代品。
// Range reduction, compensated log, exponential polynomial and staged rounding.
// 使用区间约化、补偿对数、指数多项式和显式分步舍入；无案例数据。
namespace GC { namespace cpu_math { namespace power_detail {
#include "cpu_power_seeds.h"
inline uint64_t bits(double x){uint64_t u;std::memcpy(&u,&x,8);return u;}
inline double val(uint64_t u){double x;std::memcpy(&x,&u,8);return x;}
inline double add(double x,double y){volatile double z=x+y;return z;}
inline double mul(double x,double y){volatile double z=x*y;return z;}
inline double f(double x,double y,double z){return std::fma(x,y,z);}
inline double reciprocal_seed(double d){
 uint32_t h=uint32_t(bits(d)>>32),fraction=h&0xfffffu;
 uint32_t base=(1021u<<20)+uint32_t((1ULL<<41)/((1u<<20)+fraction));
 uint32_t correction=(reciprocal_seed_bits[fraction>>5]>>(fraction&31))&1;
 return val(uint64_t(base+correction-((h>>20)-1023u)*(1u<<20))<<32);
}
inline double pow(double a,double b){
 if(b==2.)a=std::fabs(a);
 if(!(a>0.)||!std::isfinite(a))return std::pow(a,b);
 uint64_t u=bits(a);int e=int(u>>52);
 if(!e){a=mul(a,18014398509481984.);u=bits(a);e=int(u>>52)-54;}
 e-=1023;u=(u&0xfffffffffffffULL)|0x3ff0000000000000ULL;
 if(uint32_t(u>>32)>1073127582u){u-=1ULL<<52;++e;}
 double m=val(u),n=add(m,-1.),d=add(m,1.);
 // Integer decoding of the full-mantissa instruction table; no runtime GPU.
 // 全尾数指令表的整数解码；运行时无需 GPU，不按案例修正。
 double r=reciprocal_seed(d),t=f(-d,r,1.);t=f(t,t,t);r=f(t,r,r);
 double s=f(n,r,mul(n,r));double q=mul(s,s);
 const uint64_t lc[]={0x3eb0f5ff7d2cafe2ULL,0x3ed0f5d241ad3b5aULL,0x3ef3b20a75488a3fULL,0x3f1745cde4faecd5ULL,0x3f3c71c7258a578bULL,0x3f6249249242b910ULL,0x3f89999999999dfbULL};
 double p=val(lc[0]);for(int i=1;i<7;++i)p=f(p,q,val(lc[i]));
 double sl=mul(r,f(-s,n,mul(2.,add(n,-s))));
 double ph=f(q,p,val(0x3fb5555555555555ULL));
 double pl=add(f(q,p,add(val(0x3fb5555555555555ULL),-ph)),val(0xbc46a4cb00b9e7b0ULL));
 double ah=add(ph,pl),al=add(add(ph,-ah),pl);
 double ss=mul(s,s),sslo=f(s,val(bits(sl)+(1ULL<<52)),f(s,s,-ss));
 double cube=mul(ss,s),cubelo=f(ss,sl,f(ss,s,-cube));cubelo=f(sslo,s,cubelo);
 double th=mul(ah,cube),tl=f(al,cube,f(ah,cubelo,f(ah,cube,-th)));
 double hi=add(th,tl),lo=add(add(th,-hi),tl);
 th=add(s,hi);tl=add(add(add(s,-th),hi),lo);tl=add(tl,sl);
 hi=add(th,tl);lo=add(add(th,-hi),tl);
 th=f(double(e),val(0x3fe62e42fefa39efULL),hi);
 tl=f(double(e),val(0x3c7abc9e3b39803fULL),add(lo,-add(f(-double(e),val(0x3fe62e42fefa39efULL),th),-hi)));
 hi=add(th,tl);lo=add(add(th,-hi),tl);
 th=mul(hi,b);tl=f(lo,b,f(hi,b,-th));hi=add(th,tl);lo=add(add(th,-hi),tl);
 double z=f(hi,val(0x3ff71547652b82feULL),val(0x4338000000000000ULL));
 int k=int32_t(uint32_t(bits(z)));double kd=add(z,val(0xc338000000000000ULL));
 double v=f(kd,val(0xbc7abc9e3b39803fULL),f(kd,val(0xbfe62e42fefa39efULL),hi));
 const uint64_t ec[]={0x3e5ade1569ce2bdfULL,0x3e928af3fca213eaULL,0x3ec71dee62401315ULL,0x3efa01997c89eb71ULL,0x3f2a01a014761f65ULL,0x3f56c16c1852b7afULL,0x3f81111111122322ULL,0x3fa55555555502a1ULL,0x3fc5555555555511ULL,0x3fe000000000000bULL};
 p=val(ec[0]);for(int i=1;i<10;++i)p=f(p,v,val(ec[i]));p=f(f(p,v,1.),v,1.);
 double result;
 uint32_t h=uint32_t(bits(hi)>>32)&0x7fffffffu;
 if(h<1082532651u)result=val(bits(p)+(uint64_t(int64_t(k))<<52));
 else if(h<1082607616u){int kh=k/2;result=mul(val(bits(p)+(uint64_t(int64_t(kh))<<52)),val(uint64_t(1023+k-kh)<<52));}
 else result=hi<0?0.:std::numeric_limits<double>::infinity();
 return std::isinf(result)?result:f(result,lo,result);
}
}
}}
namespace GC { namespace cpu_math {
inline double square_compatible(double x) { return power_detail::pow(x,2.); }
inline double inverse_four_thirds(double x) { return power_detail::pow(x,-4./3.); }
}}
