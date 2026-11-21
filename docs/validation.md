# Numerical and distribution validation

[简体中文](validation.zh-CN.md)

## Frozen baseline

The research release `sgs-v9-cpu`, source commit `80d00736cc9865b47a1f7cc71e2b6ae740c39d3e`, passed four complete Carlisle CPU/GPU comparisons on Windows and Linux. Each event has 245700 s, 274 frames and 18 stations; saved depth/level/momentum, maxima, station values/times and actual source/sink differences are zero in these CPU/GPU comparisons. Relative mass residuals range from 1.04e-15 to 2.60e-14. Fresh GPU tests also preserve their frozen reference. The full private history and failed probes remain archived.

## New distribution

Version 0.1.0 changes native module ownership, packaging and installed workflow entrypoints. Its own acceptance is pending. Native compiler or toolkit changes require fresh numeric checks. A passing metadata test or successful build does not certify four full events. `validation/numerical-baseline.json` records unchanged numerical source hashes; distribution acceptance is recorded separately in `packaging/acceptance.json`.

Fixed limits: synthetic mass 1e-6; complete mass 1e-4; same-state normalized operator 1e-11 and shared mass antisymmetry 1e-12; full depth/level max 1e-6 m, depth RMSE 1e-7 m, momentum absolute 1e-6 m²/s plus relative 1e-8, cumulative actual source/sink difference 1e-8. CPU thread controls require bitwise saved states and actual timesteps. Station timestamps must match exactly. Physics, CFL and tolerances are not tuned to pass.

Each unique native binary must pass the required synthetic/window/full-event controls. The same binary wrapped in wheel and conda can reuse numeric evidence after hashes are verified; both installation routes still need clean-environment tests. CPU runs on an actual no-GPU HPC node; GPU/single-node N-GPU runs use the allocated hardware. Four/eight-GPU logic tests do not certify those GPU counts or unavailable P2P paths. ASan interpreter-exit leak detection was outside the research acceptance scope. No new full ordinary 5 m HF event is claimed.

The publication gate rejects pending or missing evidence. Wheel repair, driver/runtime and glibc requirements are tested explicitly. Current artifacts are not declared published until TestPyPI/channel installation and the complete distribution matrix pass.

## Initial-state maximum output correction

Distribution controls found that the GPU running maximum used an uninitialized partial field copy and omitted the initial depth. In an independently draining basin starting at 1 m, CPU reported the correct 1 m maximum while GPU and N=1 GPU reported 0.9995 m. The correction copies the initial field into the maximum accumulator; it changes no conserved-state update, flux, friction or time step. The exact source patch is separately declared in `validation/numerical-baseline.json` and checked by reversal against the frozen source hash. The original failed control is retained, and the reversed-sign preliminary fixture is excluded from evidence. New-binary regression and full-event acceptance remain required. See [regression summary](../validation/output-maximum-regression.json).
