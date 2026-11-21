# Method, attribution and sources

[简体中文](method.zh-CN.md) · [Home](../README.md)

## Purpose and provenance

The executable extends pypims/HiPIMS with fine-terrain storage and face geometry on a coarse Cartesian finite-volume grid. Its purpose is computational efficiency without discarding all subcell terrain information. Original authors and GPLv3 notices remain in the sources. The extension is maintained by Jiabo Lu.

The inherited solver and Python interfaces originate in [pypims/pypims](https://github.com/pypims/pypims) and [HEMLab/hipims](https://github.com/HEMLab/hipims). The local SGS working tree was frozen separately because it contained uncommitted and untracked changes; upstream history alone does not identify that research implementation. The original snapshot and all audit branches are retained in the private research archive.

## Variables and discrete terms

| Quantity | Definition / location / units |
|---|---|
| Coarse area | A_c, full Cartesian cell area, m² |
| Storage | V(η)=Σ a_k max(η−z_k,0), cell, m³ |
| Equivalent depth | h=V/A_c, cell, m |
| Wetted area | A_w=dV/dη, cell, m² |
| Momentum state | hU=M/A_c, cell, m²/s |
| Velocity | U=hU/h, cell volume-weighted velocity, m/s |
| Face geometry | A_f(η)=Σ Δs_j max(η−z_f,j,0), m²; W_f=dA_f/dη, m |
| Friction depth | R=V/A_w, wide/shallow approximation, m |
| Fine output | d_k=max(η−z_k,0), m |

Face controlling elevation uses the larger of the two neighboring fine elevations. Each HLLC problem uses a common width W*=max(W_L,W_R), with reconstructed depths A_L/W* and A_R/W*. This is the current equivalent-rectangle pressure approximation, not an exact pressure integral for every compound section.

Storage updates use actual face flux Q in m³/s. The shared donor factor θ=min(1,V/(Δt Σ Q_out)) limits outflow; pressure and bed corrections remain paired in momentum. v9 solves the fixed-C_f implicit friction equation algebraically, with C_f=g n²/R^(4/3). Solving this equation accurately does not establish that the closure represents every fine-scale velocity distribution.

Tables use float storage and CUDA texture interpolation; conserved state arithmetic uses double precision. Lookup quantization and arithmetic errors are checked separately. Flat geometry and above-table extrapolation use valid wetted/effective area; planar wet perimeter is not interpreted as cross-sectional wetted perimeter.

## Adopted concepts and comparison-only code

| Source and pinned scope | Role here | Not adopted |
|---|---|---|
| Casulli; Volp et al. | Storage/water-level separation and integration of fine geometry; compare closure assumptions | Their complete semi-implicit or staggered discretization |
| [SFINCS v2.5.0 momentum](https://github.com/Deltares/SFINCS/blob/v2.5.0_Hautacam_release/source/src/sfincs_momentum.f90) and [continuity](https://github.com/Deltares/SFINCS/blob/v2.5.0_Hautacam_release/source/src/sfincs_continuity.f90) | Compare wet fraction, representative friction and volume inversion; examine unresolved meander limitations | Linear-inertial formulas and fitted tortuosity corrections |
| [ADCIRC v56.0.0 subgridLookup.F](https://github.com/adcirc/adcirc/blob/v56.0.0/src/subgridLookup.F) | Compare separate friction, wetting/momentum and advection lookup quantities | ADCIRC finite-element coefficients |
| [MPAS pinned source](https://github.com/E3SM-Project/E3SM/blob/fc6adbbd05871042c53c21e294b6ae56a1a25b5c/components/mpas-ocean/src/shared/mpas_ocn_subgrid.F) | Compare volume, wet fraction and drag at cell/edge/vertex locations | Ocean-layer operators and their closures |
| Kennedy et al.; Begmohammadi et al. | Interpret missing closure and connectivity information | Additional moments, clones or multiple water levels |
| Kurganov | Separate conservation, lake-at-rest balance and positivity checks | A wholesale replacement of the inherited numerical scheme |

The SFINCS paper uses v2.1.1; the inspected source uses v2.5.0. These versions are recorded separately. Consulting source code is not a claim of direct transplantation or equivalence. External models are not treated as truth for Carlisle.

## Source map

| Implementation | Responsibility |
|---|---|
| [SubGridSampling.py](../pypims/IO/SubGridSampling.py) | Global geometry tables and inverse storage |
| [cuda_advection_NSWEs.h](../pypims/lib/include/operators/cuda_advection_NSWEs.h) | Table/state definitions and common lookup |
| [cuda_advection_NSWEs.cu](../pypims/lib/src/operators/cuda_advection_NSWEs.cu) | Face reconstruction, HLLC and donor limiting |
| [cuda_friction.cu](../pypims/lib/src/operators/cuda_friction.cu) | v9 implicit friction |
| [cuda_flood_solvers.cu](../pypims/apps/cudaFloodSolversPybind/cuda_flood_solvers.cu) | Loading, time integration, sources and output |

## Interpretation limits

A single water level cannot distinguish isolated internal basins with identical effective tables. Equal volume and mean momentum do not fix momentum second moments or nonlinear friction. Unresolved bends can combine path and direction effects. Round 3 demonstrated controlled counterexamples and some Carlisle-local responses; it did not identify unique global error shares. No new closure, independent basin state or calibrated coefficient is included in v9.

## Papers

- Casulli (2009; first published online 2008), *A high-resolution wetting and drying algorithm for free-surface hydrodynamics*. https://doi.org/10.1002/fld.1896
- Volp, van Prooijen & Stelling (2013), *A finite volume approach for shallow water flow accounting for high-resolution bathymetry and roughness data*. https://doi.org/10.1002/wrcr.20324
- *Subgrid corrections for the linear inertial equations of a compound flood model – a case study using SFINCS 2.1.1 Dollerup release* (2025). https://doi.org/10.5194/gmd-18-843-2025
- Kennedy et al. (2019), *Subgrid theory for storm surge modeling*. https://doi.org/10.1016/j.ocemod.2019.101491
- Begmohammadi et al. (2021), *Subgrid surface connectivity for storm surge modeling*. https://doi.org/10.1016/j.advwatres.2021.103939
- Kurganov (2018), *Finite-volume schemes for shallow-water equations*. https://doi.org/10.1017/S0962492918000028


## CPU execution and method provenance

The CPU release preserves the v9 equations, variables and SGS assumptions above while adding host arrays and OpenMP execution. Texture, norm and power compatibility reproduce the verified finite-precision GPU arithmetic; they introduce no new conveyance, meander or momentum-closure coefficient and require no GPU at runtime. Independent probes, failed controls and limits are documented in the [C143 arithmetic record](validation.md) and [CPU release acceptance](validation.md). Paper and source-code attribution retains the adopted/comparison/not-adopted distinctions above.
