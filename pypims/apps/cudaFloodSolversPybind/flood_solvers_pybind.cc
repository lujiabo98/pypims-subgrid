// ======================================================================================
// Name                :    High-Performance Integrated Modelling System
// Description         :    This code pack provides a generic framework for developing 
//                          Geophysical CFD software. Legacy name: GeoClasses
// ======================================================================================
// Version             :    1.0.1 
// Author              :    Xilin Xia
// Create Time         :    2014/10/04
// Update Time         :    2020/04/26
// ======================================================================================
// LICENCE: GPLv3 
// ======================================================================================


/*!
\file urban_flood_simulator.cu
\brief Source file for component test

*/

#include "cuda_flood_solvers.h"
#include "cpu_flood_solvers.h"
#include <pybind11/pybind11.h>

namespace py = pybind11;

#ifndef PYPIMS_MODULE_NAME
#define PYPIMS_MODULE_NAME _flood_cpu
#endif
PYBIND11_MODULE(PYPIMS_MODULE_NAME, m) {
  m.doc() = "core engine for hipims model"; // optional module docstring

#if PYPIMS_ENABLE_CUDA
  m.def("run", &run, "Run a prepared ordinary-grid or SGS case on one logical CUDA device.\n"
        "使用一个逻辑 CUDA 设备运行已准备的普通网格或亚网格案例。");
  m.def("run_mgpus", &run_mgpus, "Run a prepared case on single-node N GPUs using the shared solver stages.\n"
        "使用单节点 N 张 GPU 及共用求解阶段运行已准备的案例；N 由分区输入指定。");
#else
  auto unavailable=[](const std::string&){throw std::runtime_error("CUDA backend was not built; use flood.run_cpu. / 未构建 CUDA 后端，请使用 flood.run_cpu。");};
  m.def("run",unavailable);m.def("run_mgpus",unavailable);
#endif
  py::dict cpu_build;
#ifdef _MSC_VER
  cpu_build["compiler"]="MSVC";cpu_build["compiler_version"]=_MSC_FULL_VER;
#else
  cpu_build["compiler"]="GCC-compatible";cpu_build["compiler_version"]=__VERSION__;
#endif
  cpu_build["cxx_standard"]=__cplusplus;
  cpu_build["openmp"] =
#if PYPIMS_HAS_OPENMP
    true;
#else
    false;
#endif
  cpu_build["cuda"] = bool(PYPIMS_ENABLE_CUDA);
  cpu_build["cuda_toolkit"] = PYPIMS_CUDA_VERSION;
  cpu_build["architectures"] = PYPIMS_CUDA_TARGETS;
  m.attr("build_info") = cpu_build;
  m.attr("__version__") = "0.1.0";
  // Capture this native module, never the Python facade's path.
  // 捕获本原生模块，不使用 Python 包装层的文件路径。
  std::string native_name=py::str(m.attr("__name__"));
  m.def("run_cpu",[cpu_build,native_name](const std::string& folder,py::object threads){
    int n=threads.is_none()?0:threads.cast<int>();
    if(!threads.is_none() && n<=0)throw py::value_error("num_threads must be positive / 线程数必须为正");
    auto provenance=py::module_::import("pypims._cpu_runtime");
    auto native_file=py::module_::import(native_name.c_str()).attr("__file__");
    auto context=provenance.attr("begin")(folder,threads,cpu_build,native_file);
    try {
      int result;
      {py::gil_scoped_release release;result=run_cpu(folder,n);}
      provenance.attr("finish")(context);return result;
    }catch(const std::exception& error){provenance.attr("finish")(context,py::str(error.what()));throw;}
  },py::arg("case_dir"),py::arg("num_threads")=py::none(),
  "Run the ordinary-grid or SGS model on CPU, optionally using OpenMP.\n"
  "仅用 CPU 运行普通网格或亚网格模型，可选 OpenMP 并行。");
}
