#pragma once
#include <cstddef>
namespace sgcpu {
// One small OpenMP region avoids compiler-specific outlining of solver objects.
// 使用单一小型 OpenMP 区域，避免编译器直接展开复杂求解器对象。
void parallel_dispatch(size_t n,void* context,void(*work)(void*,unsigned));
int parallel_team_size();
template<class Body>void parallel_cells(size_t n,Body body){
 parallel_dispatch(n,&body,[](void* context,unsigned j){(*static_cast<Body*>(context))(j);});
}
}
