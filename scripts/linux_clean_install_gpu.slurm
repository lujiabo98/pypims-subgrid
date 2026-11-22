#!/bin/bash
#SBATCH -p hgpu2p
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 2
#SBATCH --gres=gpu:2
#SBATCH --time=02:00:00
#SBATCH --job-name=sgs-clean-gpu-install
#SBATCH --output=sgs-clean-gpu-install-%j.log
# Reuse four CPU-accepted prefixes; install add-ons only in a real GPU allocation.
# 复用四个 CPU 已验收前缀；仅在真实 GPU 分配中安装 CUDA 扩展。
# Adapt GRES and host CPUs together for N GPUs; no device count is fixed in the runner.
# 使用 N GPU 时同步调整 GRES 与 CPU 配额；运行器不固定设备数量。
source /etc/profile
set -eo pipefail
module purge
module load anaconda3/2023.09
: "${SGS_INSTALL_ROOT:?Set the verified transferred installation bundle root}"
: "${SGS_INSTALL_OUTPUT:?Set a NEW GPU-stage output directory}"
export PYTHONUTF8=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1
unset PYTHONPATH PYTHONHOME
read -r -a devices <<< "$(python - <<'PY'
import os
visible=[v for v in os.environ.get('CUDA_VISIBLE_DEVICES','').split(',') if v and v not in ('NoDevFiles','-1')]
if not visible:raise RuntimeError('No actual GPU allocation is visible')
print(' '.join(map(str,range(len(visible)))))
PY
)"
python "$SGS_INSTALL_ROOT/scripts/linux_install_acceptance.py" \
  --plan "$SGS_INSTALL_ROOT/plan.json" --mode gpu --output "$SGS_INSTALL_OUTPUT" --devices "${devices[@]}"
