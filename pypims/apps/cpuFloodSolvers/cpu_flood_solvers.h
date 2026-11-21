#pragma once
#include <string>
// Zero threads selects the constrained OpenMP default; positive values are explicit.
// 零表示按分配资源选择 OpenMP 默认线程数，正数为显式选择。
int run_cpu(const std::string& case_dir,int num_threads=0);
