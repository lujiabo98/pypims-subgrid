#!/bin/bash
#SBATCH -p hcpu48y
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 12
#SBATCH --time=02:00:00
#SBATCH --job-name=sgs-backend-build
# Build in a compute allocation; no simulation or GPU allocation is required.
# 在计算资源分配中构建，不执行模拟，也不需要申请 GPU。
source /etc/profile
set -eo pipefail
: "${SGS_SOURCE:?Set the clean source checkout}"
: "${SGS_ENV:?Set the prepared build environment prefix}"
: "${SGS_WHEELHOUSE:?Set a NEW wheel output directory}"
component="${SGS_COMPONENT:-cpu}"
module purge
module load gcc/10.5.0 anaconda3/2023.09
if [ "$component" = cuda12 ]; then
  module load cuda/12.8.0
  export PYPIMS_CUDA_ARCHITECTURES="${PYPIMS_CUDA_ARCHITECTURES:-86-real;86-virtual;120-real;120-virtual}"
elif [ "$component" != cpu ]; then
  echo 'SGS_COMPONENT must be cpu or cuda12' >&2
  exit 2
fi
export PATH="$SGS_ENV/bin:$PATH" PYPIMS_DISTRIBUTION="$component"
export CMAKE_ARGS="${CMAKE_ARGS:--DPYPIMS_ENABLE_OPENMP=ON}"
export CMAKE_BUILD_PARALLEL_LEVEL="$SLURM_CPUS_PER_TASK"
test ! -e "$SGS_WHEELHOUSE"
mkdir -p "$SGS_WHEELHOUSE"
python -V
gcc --version
cmake --version
python -m pip wheel "$SGS_SOURCE" --no-deps --no-build-isolation --wheel-dir "$SGS_WHEELHOUSE"
sha256sum "$SGS_WHEELHOUSE"/*.whl
