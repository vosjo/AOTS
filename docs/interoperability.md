# AOTS ↔ ASTRA interoperability

## Breaking changes (this release)

- Analysis category `rv_solution` removed; use `rv_curve` for all radial-velocity data.
- RV curve HDF5 files support **v2 multi-fit layout** (`rv_curve_format_version=2`).
- New fields on `Analysis`: `spectrum`, `lightcurve`, `is_best_fit`.
- New API prefix: `/api/interop/`.

## RV curve HDF5 v2

```
/
  type: RC
  rv_curve_format_version: 2
  best_fit_id: <fit-id>
  DATA/measurements/     # time, rv, err_formal; optional err_sys, component (SB2: 1/2), flagged (0/1)
  FITS/<fit-id>/
    attrs: isBestFit, method, label
    PARAMETERS/
    MODEL/
```

Legacy single-fit files (root `PARAMETERS` + `MODEL`) remain readable.

Migrate existing files:

```bash
python manage.py migrate_rv_hdf5_layout
```

## ASTRA `.astra` packages

- Magic: `ASTRAPKG`, format version 1.0
- Compressed JSON manifest + binary blob pool
- Import: `POST /api/interop/astra/import/` (field `file`, `project`, optional `star_names`)
- Export: `POST /api/interop/astra/export/` (`star_ids`, export flags)
- Download: `GET /api/interop/astra/export/<task_id>/file/`

## Star matching on import

1. `InteropRecord` ASTRA UUID (re-import)
2. `sourceId` (normalized Gaia id) + position check
3. `tic`, `jname`, `alias` + position
4. Coordinates (2″ tolerance)
5. Create new star

Catalog IDs are stored as AOTS `Identifier` rows; roundtrip IDs use `InteropRecord.external_id`.

## Spectral / LC / SED fits

Multiple ASTRA fits for the same spectrum, light curve, or star are merged into **one container `Analysis`** with contributor fits in HDF5 `FITS/<fit_id>/`. Contributor fits keep their parameter names and units as uploaded, like the container's first fit. `InteropSubFitRecord` maps ASTRA fit UUIDs to container + fit_id for roundtrip. RV data uses one `rv_curve` analysis per star (multi-fit inside HDF5).

**TESS light curves:** AOTS FITS files store TIME as BTJD (BJD − 2457000). Export writes native `b_val`/`b_scale` plus full BJD in `b_bjd`; import converts back.

**Spectrum epochs and co-adds:** imported spectra get the star's RA/DEC, `BJD` and `EXPTIME` in the FITS header (spectrum ingestion matches stars and finds duplicates with them); export writes `time` back. ASTRA co-adds (`derivedKind: "coadd"`, dated at their members' mean epoch) are no observations: AOTS imports them as **master spectra** with instrument `"<instrument> (co-add)"` and never merges them into an existing spectrum. Export turns master spectra into `derivedKind: "coadd"` (the stacking recipe `derivedMeta` is not kept).

**Spectrum files of deleted spectra:** deleting a star or spectrum keeps its uploaded files (`SpecFile`, by design). Such orphaned files no longer block re-adding the spectrum: a new upload or import replaces them instead of being rejected as a duplicate.

**Star summary values:** import takes ASTRA's star-level `rvK`, `rvPeriod`, `teff`, `logg`, the SED masses/radii/luminosities (`sedMass1/2` → `m`, `sedRadius1/2` → `rad`, `sedLum1/2` → `L`) and the photometric inclination (`photIncl` → `incl`), with errors (`…Up`/`…Down` when ASTRA has them), as parameters of the source *ASTRA import*; a re-import replaces them. ASTRA's companion masses (`compMassMin`, `compMassTrue`) are not imported: AOTS derives them itself (`mmin2`, `mcomp2`) from K₁, P, e, M₁ and `incl`, with the same mass-function solution as ASTRA.

**Light-curve fits:** `period`, `q`, `incl`, `r1`, `r2`, `vscale`, `t1`, `t2`, `t0BJD` (null values skipped); `incl` becomes the AOTS inclination parameter. Export writes every fit of a light-curve fit container with its original ASTRA id.

**Light curve filters:** ASTRA keeps one light curve per source (`photometry.lightcurves["ATLAS"]`) with a filter dictionary (`filters`) and a per-point filter index (`b_fidx`); AOTS keeps one light curve per filter. Import splits multi-filter sources into separate curves (passband = filter, instrument = `"<source> <filter>"`, interop id `<star>:lc:<source>:<filter>`); single-filter sources such as TESS stay one curve (instrument = source). Export merges the curves of a source back into one ASTRA light curve with `filters`/`b_fidx`. LC fits are matched through their `filter` field on import and get it back on export.

**RV curves:** export maps AOTS fit parameters (`k`, `p`, `v0`, `t0`/`t00`, `phi`, …) to ASTRA keys and writes RV times with detected scale (`BJD` or `MJD`) plus both `bjd` and `mjd` fields. `phi` is derived from AOTS `t0` relative to the earliest RV point, so ASTRA’s displayed T₀ (`getT0BJD()`) matches. Each fit also carries `tRefBJD`/`tRefMJD`, but current ASTRA ignores them and recomputes the reference epoch from the earliest RV point on import (`updateFitReferences()`), which is the same epoch AOTS uses.

**Unset values:** ASTRA writes unset numbers as JSON `null` (e.g. `K2` of every SB1 fit, second-component parameters of one-component fits). Import skips them instead of storing zeros.

## Round trip: originals

Import keeps each ASTRA object as an `InteropOriginal` (per project): star, photometry container, spectrum, spectral fit, RV curve (points keyed by BJD and component, fits by id), light curve (per source), light-curve fit and SED model. Binary arrays AOTS does not use (error spectra, telluric transmission, masks, flags, magnitudes, …) are stored in an npz file next to it (`interop/originals.py`).

Export overlays the AOTS entry on the original: values AOTS manages win (names, parameters, fits, flags it knows), everything else comes back unchanged. Objects deleted in AOTS are not exported; objects added in AOTS are exported as before. Fields where AOTS only has placeholders keep the original: RV point `id`/`source`/`time`, SED `components`/`objectName`/`isBestFit`/`observed`, the `has…` flags, and an unset RV `t0` (ASTRA states the epoch through `phi`). Light curves go back verbatim while AOTS still has all their points; otherwise AOTS rebuilds them. Gaia DR3 values stay star fields (`gmag`, `bp`, `rp`) for stars from ASTRA instead of also becoming photometry points.

Data imported before originals existed is exported as before; importing the package again fills in the originals.

## SB2 (double-lined) radial velocities

ASTRA tags every RV point with `component` (1 = primary, 2 = secondary) and stores the secondary semi-amplitude as `K2` (`K2Err`, `K2ErrUp`/`K2ErrDown`). Both stars share `period`, `ecc`, `omega`, `phi` and `gamma`; the secondary moves in antiphase.

- **Import:** points go to `DATA/measurements` with an extra `component` column (only written when the curve has secondary points, so SB1 files keep the three-column layout). `K` → `k1`, `K2` → `k2`, `gamma` → `v01`.
- **Export:** each point gets `component` from that column; `k2` → `K2`.
- **Plot:** primary and secondary measurements are drawn as separate series.

## RV points, epochs and model curves

- **Errors and flags:** ASTRA's systematic error (`errSys`) and `flagged` go to the optional `err_sys` and `flagged` columns and back on export. Plots combine `err_formal` and `err_sys` in quadrature (as ASTRA) and draw flagged points hollow; ASTRA excludes them from fits.
- **Epoch:** ASTRA leaves `t0` unset (0) and stores `phi` relative to the earliest RV point. Import stores `t0 = t_ref − s·phi·P` (BJD of phase 0; `s = −1` for eccentric fits, else 1), the value ASTRA shows as T₀; export derives `phi` from `t0` the same way. An unset period (0) is not stored.
- **Model curve:** RV fits rarely carry a `MODEL`; the plot then computes a Keplerian curve from `p`, `t0`, `e`, `omega`, `k1`/`k2`, `v01` in ASTRA's convention (phase 0 = periastron for eccentric orbits, `γ + K sin(2π·phase)` for circular ones) — `analysis/auxil/rv_model.py`. Files imported before the epoch conversion (`t0 = 0`) fall back to `phi` and the earliest point. With a complete orbit the detail page also offers the curve folded on phase.

## Two-component spectral fits

ASTRA fits with `nComp: 2` carry a second set of atmosphere parameters (`teff2`, `logg2`, `he2`, `vsini2`, `rv2`, `metal2`, `macro2`, `micro2`, symmetric errors only) plus the surface ratio `surRatio`.

- **Parameters:** both components are stored with suffixes (`teff1`/`teff2`, `logg1`/`logg2`, …) so the database gets Primary/Secondary parameters; `surRatio` → `surface_ratio`. One-component fits keep the unsuffixed names (`teff`, `logg`, …).
- **Models:** `b_modelC1`/`b_modelC2` → `FITS/<id>/MODEL/component_1` and `component_2` (plotted with the total model); `b_lightC1` → `light_fraction_1` with `datatype = auxiliary` (stored for export, not plotted).
- **Export:** every fit of a spectral fit container is exported (`FITS/<fit_id>/`), with its original ASTRA id when it was imported. `nComp`, second-component parameters, `surRatio` and the component model blobs are written back.

Not converted yet: element abundances (`abund`), grid-edge `limits`, telluric parameters and transmission, and the continuum/ignore arrays (`b_splines`, `b_ignore`).

**Photometry / SED:** export supports both ISIS SED HDF5 (`info`/`results/iminimize/CI`/`master/sed`) and AOTS generic `sedfit` files (`DATA/Obs`, `MODEL/tmap`, `PARAMETERS/*`). SED fits export as full `sedModels[]` with parameters, model curve blobs, and observed photometry.

**Deferred ASTRA changes:** see [astra_interop_todo.md](astra_interop_todo.md).
