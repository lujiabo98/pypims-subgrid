#ifndef PYPIMS_FORCING_CLOCK_H
#define PYPIMS_FORCING_CLOCK_H
#include <vector>
#include <algorithm>
// Piecewise linear forcing is integrated exactly by midpoint sampling when
// each step is restricted to the next forcing knot.
// 每步截断至下一强迫断点时，中点采样可精确积分分段线性强迫。
class ForcingClock {
  std::vector<GC::Scalar> knots_;
public:
  void add(GC::cu2dArray<GC::Scalar>& a) {
    for(unsigned i=0;i<a.length();++i)
      for(unsigned j=0;j<a.dims_host_ptr()[i];++j)
        knots_.push_back(a.host_ptr()[j*a.length()+i]);
    std::sort(knots_.begin(),knots_.end());
  }
  GC::Scalar limit(GC::Scalar t, GC::Scalar dt) const {
    auto it=std::upper_bound(knots_.begin(),knots_.end(),t+1e-9);
    return it==knots_.end()?dt:std::min(dt,*it-t);
  }
};
#endif
