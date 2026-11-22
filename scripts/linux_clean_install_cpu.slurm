#!/bin/bash
#SBATCH -p hcpu48y
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 12
#SBATCH --time=02:00:00
#SBATCH --job-name=sgs-clean-cpu-install
#SBATCH --output=sgs-clean-cpu-install-%j.log
# Real no-GPU installation/graphics checks; no CUDA module or GPU request.
# 真实无 GPU 的安装/图形检查；不加载 CUDA 模块，也不申请 GPU。
source /etc/profile
set -eo pipefail
module purge
module load anaconda3/2023.09
: "${SGS_INSTALL_ROOT:?Set the verified transferred installation bundle root}"
: "${SGS_INSTALL_OUTPUT:?Set a NEW output directory}"
mode="${SGS_INSTALL_MODE:-cpu}"
if [ "$mode" != cpu ] && [ "$mode" != graphics ]; then
  echo 'Use the GPU template for the GPU phase' >&2
  exit 2
fi
export PYTHONUTF8=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1
unset PYTHONPATH PYTHONHOME
python "$SGS_INSTALL_ROOT/scripts/linux_install_acceptance.py" \
  --plan "$SGS_INSTALL_ROOT/plan.json" --mode "$mode" --output "$SGS_INSTALL_OUTPUT"
