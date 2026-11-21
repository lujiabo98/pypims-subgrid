#!/bin/bash
#SBATCH -p hgpu2
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 2
#SBATCH --gres=gpu:2
#SBATCH --time=08:00:00
#SBATCH --job-name=sgs-gpu-production
# Adapt the GRES directive to N; use only allocated logical devices.
# 将 GRES 指令调整为 N，仅使用分配后的逻辑设备。
set -euo pipefail
: "${SGS_ENV:?Set the accepted environment prefix}"
: "${SGS_BUNDLE:?Set the frozen input bundle}"
: "${SGS_OUTPUT:?Set a NEW run root}"
export PATH="$SGS_ENV/bin:$PATH"
export OPENBLAS_NUM_THREADS=1
N="$(python - <<'PY'
import os
visible=[x.strip() for x in os.environ.get('CUDA_VISIBLE_DEVICES','').split(',') if x.strip()]
if not visible or any(x in ('-1','NoDevFiles') for x in visible):
    raise RuntimeError('No allocated visible GPU devices')
n=int(os.environ.get('SGS_GPUS',len(visible)))
if n<1 or n!=len(visible):raise RuntimeError('SGS_GPUS differs from the allocated device count')
print(n)
PY
)"
read -r -a DEVICES <<< "$(python -c 'import sys;print(" ".join(map(str,range(int(sys.argv[1])))))' "$N")"
BACKEND=mgpu
if [ "$N" -eq 1 ]; then BACKEND=gpu; fi
for dx in 25 50 100 200; do
  pypims-subgrid carlisle run --bundle "$SGS_BUNDLE" --manifest "$SGS_BUNDLE/manifest.json" \
    --resolution "$dx" --case "$SGS_OUTPUT/Coarse_${dx}m" --backend "$BACKEND" --devices "${DEVICES[@]}"
done
