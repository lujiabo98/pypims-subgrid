#!/bin/bash
#SBATCH -p hcpu48
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 48
#SBATCH --exclusive
#SBATCH --time=08:00:00
#SBATCH --job-name=sgs-cpu-production
# Production CPU run, not a build/acceptance job.
# 正式 CPU 运行，不执行构建或审计矩阵。
set -euo pipefail
: "${SGS_ENV:?Set the accepted environment prefix}"
: "${SGS_BUNDLE:?Set the frozen input bundle}"
: "${SGS_OUTPUT:?Set a NEW run root}"
export PATH="$SGS_ENV/bin:$PATH"
export OMP_NUM_THREADS="$SLURM_CPUS_PER_TASK" OPENBLAS_NUM_THREADS=1
python -c 'import os; assert len(os.sched_getaffinity(0)) >= int(os.environ["SLURM_CPUS_PER_TASK"])'
for dx in 25 50 100 200; do
  pypims-subgrid carlisle run --bundle "$SGS_BUNDLE" --manifest "$SGS_BUNDLE/manifest.json" \
    --resolution "$dx" --case "$SGS_OUTPUT/Coarse_${dx}m" --backend cpu --threads "$SLURM_CPUS_PER_TASK"
done
