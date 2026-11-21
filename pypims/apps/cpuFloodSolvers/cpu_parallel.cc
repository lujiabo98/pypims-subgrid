#include "cpu_parallel.h"
#ifdef _OPENMP
#include <omp.h>
#endif
namespace sgcpu {
int parallel_team_size(){
 int count=1;
#ifdef _OPENMP
#pragma omp parallel shared(count)
 {
#pragma omp single
  count=omp_get_num_threads();
 }
#endif
 return count;
}
void parallel_dispatch(size_t n,void* context,void(*work)(void*,unsigned)){
#pragma omp parallel for schedule(static)
 for(long long j=0;j<static_cast<long long>(n);++j)work(context,unsigned(j));
}
}
