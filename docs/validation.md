# Numerical and distribution validation

[简体中文](validation.zh-CN.md)

## Frozen baseline

The research release `sgs-v9-cpu`, source commit `80d00736cc9865b47a1f7cc71e2b6ae740c39d3e`, passed four complete Carlisle CPU/GPU comparisons on Windows and Linux. Each event has 245700 s, 274 frames and 18 stations; saved depth/level/momentum, maxima, station values/times and actual source/sink differences are zero in these CPU/GPU comparisons. Relative mass residuals range from 1.04e-15 to 2.60e-14. Fresh GPU tests also preserve their frozen reference. The full private history and failed probes remain archived.

## Historical identifiers and public source snapshots

This repository starts a clean Git history. Historical research tags and commit hashes identify provenance in the retained private project history; those commit objects and tags are not checkout targets in this public history. The [source-lineage mapping](../validation/source-lineage.json) records the verified research tag targets and their relationship to the public import.

| Research tag | Historical commit | Public source relationship |
|---|---|---|
| `sgs-v9-single` | `b7ece39b04364a6edf45652a2b9ae473cb79e3d4` | Earlier single-GPU predecessor; no file-equivalence assertion |
| `sgs-v9-multigpu` | `204afea590f6c26033138823afe143448be04cff` | Earlier single-node N-GPU predecessor; no file-equivalence assertion |
| `sgs-v9-cpu` | `80d00736cc9865b47a1f7cc71e2b6ae740c39d3e` | Baseline for the normalized numerical-source manifest |

The public import commit is `71cca081bdb85859e6f53e00da9754a33c448e34`, with tree `e7b5424fc9e84ae68a40e15c600eb239fb03154a`. All 142 files listed in the [numerical-source manifest](../validation/numerical-baseline.json), read from that import commit with only CRLF-to-LF normalization, match the original baseline hashes. This verifies the listed files; it does not assert equality of the entire repository, package layout, build configuration or binary ABI.

After import, commit `6cb86d32bcff7181631e915a2e5c77ebcab8591c` introduces the separately declared initial-state maximum-depth output patch. The [source checker](../scripts/check_numerics.py) checks 141 unchanged listed files and exactly reverses that one declared patch before checking the remaining original hash. Packaging, bindings and build changes are tracked in the new public history. Use a commit or release tag from this repository for public source retrieval. The [0.1.0 distribution acceptance manifest](../packaging/acceptance.json) binds the tested packages to their native binary hashes.

## New distribution

Version 0.1.0 changes native module ownership, packaging and installed workflow entrypoints. The 0.1.0 binaries passed clean installation and complete-event checks on Windows and Linux. On Linux, Python 3.10 and 3.11 each covered 25, 50, 100 and 200 m in a direct CPU versus single-GPU comparison. Across all eight comparisons, the four state components agreed exactly at all 274 saved times. The event maximum-depth maps also agreed exactly. All 18 stations had identical values and timestamps. The largest relative mass residual was 2.60e-14. Changes to a native compiler or toolkit require fresh numerical checks.

Fixed limits: synthetic mass 1e-6; complete mass 1e-4; same-state normalized operator 1e-11 and shared mass antisymmetry 1e-12; full depth/level max 1e-6 m, depth RMSE 1e-7 m, momentum absolute 1e-6 m²/s plus relative 1e-8, cumulative actual source/sink difference 1e-8. CPU thread controls require bitwise saved states and actual timesteps. Station timestamps must match exactly. Physics, CFL and tolerances are not tuned to pass.

Each unique native binary must pass the required synthetic/window/full-event controls. The same binary wrapped in wheel and conda can reuse numeric evidence after hashes are verified; both installation routes still need clean-environment tests. CPU runs on an actual no-GPU HPC node; GPU/single-node N-GPU runs use the allocated hardware. Four/eight-GPU logic tests do not certify those GPU counts or unavailable P2P paths. ASan interpreter-exit leak detection was outside the research acceptance scope. No new full ordinary 5 m HF event is claimed.

The publication gate rejects pending or missing evidence. Wheel repair, driver/runtime and glibc requirements are tested explicitly. The four [test registry jobs](https://github.com/lujiabo98/pypims-subgrid/actions/runs/46805354386) verified installation of the 0.1.0 release files on Windows and Linux with Python 3.10 and 3.11.

Postprocessing also validates the original run and reference indices before reading rasters. A relative mass residual must be finite, nonnegative and within the unchanged complete-event limit. The HF reference must contain exactly 274 unique, unshifted timestamps from 0 to 245700 s at 900 s intervals. Fractional timestamp shifts and duplicate frames are rejected before integer conversion; they cannot be hidden by dictionary keys. These input checks leave metrics for valid frozen data unchanged.

## Initial-state maximum output correction

Distribution controls found that the GPU running maximum used an uninitialized partial field copy and omitted the initial depth. In an independently draining basin starting at 1 m, CPU reported the correct 1 m maximum while GPU and N=1 GPU reported 0.9995 m. The correction copies the initial field into the maximum accumulator; it changes no conserved-state update, flux, friction or time step. The exact source patch is separately declared in `validation/numerical-baseline.json` and checked by reversal against the frozen source hash. The original failed control is retained, and the reversed-sign preliminary fixture is excluded from evidence. The [regression summary](../validation/output-maximum-regression.json) records the original synthetic control. The 0.1.0 complete-event comparisons also passed for the corrected binaries.

## Observation-time endpoint classification

Real-data postprocessing controls identified an observation-selection difference between the legacy audit environment (Python 3.7.12, Pandas 1.3.5, NumPy 1.21.6) and the candidate environment (Python 3.11.18, Pandas 1.5.3, NumPy 1.24.4). The source timestamp `2005-01-09T20:15:00`, relative to `2005-01-07T00:00:00`, is exactly 245700000000000 ns. The older `.dt.total_seconds()` result is `245700.00000000003`, so a floating `<=245700` test excludes the legitimate Good-quality endpoint. The candidate result is `245700.0`. Integer nanoseconds are identical in both environments; division by `1e9` gives `245700.0`, while multiplication by `1e-9` reproduces the older excess. The [minimal counterexample and evidence hashes](../validation/observation-time-conversion.json) record these observations without redistributing raw station levels or private paths.

The physical observation window includes both 900 s and 245700 s. Production selection compares integer elapsed nanoseconds against those inclusive bounds, retains the existing finite-value and Good-quality conditions, and converts the selected times to seconds by division only afterwards. Each station has 273 valid samples in the complete physical window; the legacy calculation kept 272. Recorded comparisons at common source times have zero observed-value differences and a maximum interpolated simulation-value difference of 1.7763568394002505e-15 m. Preserve the original observation tables with their legacy sample set, report the corrected complete-window observed-stage metrics, and report the common-physical-time regression separately. Removing the valid endpoint to reproduce a legacy table is not an acceptable regression control.

The production integer-mask fix passed its Windows installed cp311 C10 real-data regression in task `sgs-dist-20261122T002016Z`, completed at `2026-11-22T00:22:13Z`. The complete postprocessing CLI ran with and without observations; this task did not rerun the solver. HF/SG maximum-depth, dynamic, and all 18-point depth/peak comparisons had zero differences; the mean CSI summary differed only in its last bit, about 1.11e-16. The independently endpoint-corrected observation RMSE/bias reference differed by at most about 2.22e-16. The same task passed the semantic restoration check of the 1579-file SG200 archive. The [time-conversion evidence summary](../validation/observation-time-conversion.json) identifies the exact postprocessing source hash and the scope of these checks. The installed 0.1.0 Linux CPU CLI also passed both modes. The five reference tables without observations, seven with observations and six arrays in each mode all had zero maximum absolute difference from the frozen baseline. Each mode produced four figures in both English and Chinese. All eight image files per mode passed verification. The observation run covered 273 samples in each of 15 station/grid groups.

This correction leaves physical forcing, source timestamps, elevation offsets, solver states and HF flood-score definitions unchanged. A changed observed-stage summary caused by its corrected sample set is reported as an observation-evaluation change, not as a change to model physics or improved HF agreement. The historical observation tables remain legacy evidence.
