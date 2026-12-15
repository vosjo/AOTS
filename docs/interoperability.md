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

## Gaia release

AOTS uses **Gaia DR4** (`stars/services/gaia_archive.py`), like ASTRA 0.12+:

- *Fetch* (star page, star list, star creation from SIMBAD): ESA Gaia archive TAP, `gaiadr4.gaia_source` (VizieR has no DR4 table). A star's Gaia id is used when it has one; a DR3 id is mapped to DR4 through `gaiadr4.dr3_neighbourhood` (about 1.6 % of sources changed their id); otherwise the nearest source within 2″ (DR4 positions refer to J2017.5). Stored: bands `GAIA4.G/BP/RP`, parameters `parallax`, `pmra`, `pmdec`, `ruwe` and the derived `mag`, `bp_rp`, `absolute_g_mag` of the source *Gaia DR4*, aliases „Gaia DR4 <id>“ and „Gaia DR3 <id>“ (SIMBAD and most tables still use the DR3 id). Bulk fetches look up known ids in batches of 500. The anonymous archive queue is often full after a release (HTTP 429, sometimes an HTML page with status 200): AOTS waits and retries, then reports that the archive is busy; other answers that are not a CSV table are reported as archive errors. CSV star uploads store their Gaia columns as DR4 unless the upload (or a `gaia_release` column) says DR3.
- *Consensus:* source priority Gaia DR4 → DR3 → DR2 (migration `analysis` 0033 updates existing projects). DR3 values from earlier fetches or older ASTRA packages stay under the source *Gaia DR3* (bands `GAIA3.*`).
- *Photometry:* bands `GAIA4.G/BP/RP` use the DR4 pivot wavelengths and the flux of magnitude 0 in Gaia's VEGAMAG system, c_λ·10^(0.4·ZP) from the DR4 photometric system v3.5 (G 2.591e-9, BP 4.209e-9, RP 1.296e-9 erg s⁻¹ cm⁻² Å⁻¹). The fetch also stores RUWE and the parallax/proper-motion correlations.
- *ASTRA:* `gaiaRelease` names the release of the star's Gaia values and `sourceId`; DR4 values are stored as *Gaia DR4* / `GAIA4.*`, packages without it (before ASTRA 0.12) as DR3. `sourceIdDr3` becomes the „Gaia DR3“ alias and is used for matching. Export writes `sourceId`, `sourceIdDr3` and `gaiaRelease` from the aliases, and the star's Gaia fields from DR4 when it has them.

## Star page panels

Besides the parameter table the star page shows, when there is data: *Kinematics*, *Data quality* (Gaia RUWE with a note above 1.4, the parallax/proper-motion correlations, TESS CROWDSAP = share of the TESS aperture flux from the target, with a note below 0.8; from ASTRA `plx_pmra_corr` …, `tessCrowdsap` and the Gaia fetch), *Evolutionary tracks* (format 1.2: the adopted fit `trk` as parameters `m_track`, `m_core`, `m_env`, `age`, `age_max`, `age_he0`, `y_c`, `eep` of the primary, with family, plane, inputs and ASTRA's stale mark; the fits `trackFits` go back unchanged), *Element abundances* and *References* (ADS links; editors can fetch SIMBAD's bibliography — simbad.cds.unistra.fr, else the mirror simbad.harvard.edu — and add or remove bibcodes).

## Catalogue services (CDS and mirrors)

`stars/services/cds.py` reaches CDS services through their mirrors, as ASTRA does since CDS's SIMBAD and VizieR hosts failed in December 2026. Each call tries the server that answered last first; errors (not empty results) move on to the next one, and a failure of all of them is reported as "not reachable".

- *VizieR* (photometry fetch, star creation): vizier.cds.unistra.fr, vizier.cfa.harvard.edu, vizier.idia.ac.za (astroquery with `vizier_server`).
- *Names* (resolve, star creation, aliases): Sesame (`nph-sesame/-oxpI/S` at CDS, CfA, IDIA) gives SIMBAD's main id, position, spectral type and all aliases; SIMBAD TAP (simbad.cds.unistra.fr, simbad.harvard.edu, queried directly) is the fallback and also serves the bibliography.

## Star matching on import

1. `InteropRecord` ASTRA UUID (re-import)
2. `sourceId` (normalized Gaia id; DR4 or DR3, plus `sourceIdDr3`) + position check
3. `tic`, `jname`, `alias` + position
4. Coordinates (2″ tolerance)
5. Create new star

Catalog IDs are stored as AOTS `Identifier` rows; roundtrip IDs use `InteropRecord.external_id`.

## Spectral / LC / SED fits

Multiple ASTRA fits for the same spectrum, light curve, or star are merged into **one container `Analysis`** with contributor fits in HDF5 `FITS/<fit_id>/`. Contributor fits keep their parameter names and units as uploaded, like the container's first fit. `InteropSubFitRecord` maps ASTRA fit UUIDs to container + fit_id for roundtrip. RV data uses one `rv_curve` analysis per star (multi-fit inside HDF5).

**TESS light curves:** AOTS FITS files store TIME as BTJD (BJD − 2457000). Export writes native `b_val`/`b_scale` plus full BJD in `b_bjd`; import converts back.

**Spectrum epochs and co-adds:** imported spectra get the star's RA/DEC, `BJD` and `EXPTIME` in the FITS header (spectrum ingestion matches stars and finds duplicates with them); export writes `time` back. ASTRA co-adds (`derivedKind: "coadd"`, dated at their members' mean epoch) are no observations: AOTS imports them as **master spectra** with instrument `"<instrument> (co-add)"` and never merges them into an existing spectrum. Export turns master spectra into `derivedKind: "coadd"` (the stacking recipe `derivedMeta` is not kept).

**Spectrum files of deleted spectra:** deleting a star or spectrum keeps its uploaded files (`SpecFile`, by design). Such orphaned files no longer block re-adding the spectrum: a new upload or import replaces them instead of being rejected as a duplicate.

**Star summary values:** import takes ASTRA's star-level `rvK`, `rvPeriod`, `teff`, `logg`, the SED masses/radii/luminosities (`sedMass1/2` → `m`, `sedRadius1/2` → `rad`, `sedLum1/2` → `L`) and the photometric inclination (`photIncl` → `incl`), with errors (`…Up`/`…Down` when ASTRA has them), as parameters of the source *ASTRA import*; a re-import replaces them. He (`he`, log n_He/n_H; marked fixed when ASTRA has no error for it) and RUWE from the best SED model are taken as well. ASTRA adopts these star values from its best fits (Teff/log g/He from the spectral fit, K/P from the RV fit, the inclination from the LC fit, M/R/L from the SED model): when the package carries those fits, the star copies are not imported (a re-import removes ones imported before), so the same value does not count twice in the consensus. ASTRA's companion masses (`compMassMin`, `compMassTrue`) are not imported: AOTS derives them itself (`mmin2`, `mcomp2`) from K₁, P, e, M₁ and `incl`, with the same mass-function solution as ASTRA.

**Light-curve fits:** `period` → `p`, `incl` (the AOTS inclination parameter), `r1`/`r2` → `rrel_1`/`rrel_2` (R/a), `vscale` and `t0BJD` → `t0` are imported (null values skipped). `q` and the model temperatures `t1`/`t2` are not imported: they are light-curve model quantities, not the mass ratio or effective temperatures AOTS combines into consensus values. Export writes every fit of a light-curve fit container with its original ASTRA id; the values AOTS does not import come back from the original.

**Light curve filters:** ASTRA keeps one light curve per source (`photometry.lightcurves["ATLAS"]`) with a filter dictionary (`filters`) and a per-point filter index (`b_fidx`); AOTS keeps one light curve per filter. Import splits multi-filter sources into separate curves (passband = filter, instrument = `"<source> <filter>"`, interop id `<star>:lc:<source>:<filter>`); single-filter sources such as TESS stay one curve (instrument = source). Export merges the curves of a source back into one ASTRA light curve with `filters`/`b_fidx`. LC fits are matched through their `filter` field on import and get it back on export.

**RV curves:** export maps AOTS fit parameters (`k`, `p`, `v0`, `t0`/`t00`, `phi`, …) to ASTRA keys and writes RV times with detected scale (`BJD` or `MJD`) plus both `bjd` and `mjd` fields. `phi` is derived from AOTS `t0` relative to the earliest RV point, so ASTRA’s displayed T₀ (`getT0BJD()`) matches. Each fit also carries `tRefBJD`/`tRefMJD`, but current ASTRA ignores them and recomputes the reference epoch from the earliest RV point on import (`updateFitReferences()`), which is the same epoch AOTS uses.

**Unset values:** ASTRA writes unset numbers as JSON `null` (e.g. `K2` of every SB1 fit, second-component parameters of one-component fits). Import skips them instead of storing zeros.

**Galactic kinematics:** ASTRA's heliocentric UVW (`galU`/`galV`/`galW`, U towards the Galactic centre, no LSR correction), galactocentric XYZ (`galX`/`galY`/`galZ`, kpc, Sun at X ≈ −8.4) and population probabilities (`galPThin`/`galPThick`/`galPHalo`) become parameters `gal_u` … `gal_z`, `p_thin`, `p_thick`, `p_halo` (source *ASTRA import*, with errors; prefixed because parameter names match case-insensitively and `Z` would be the metallicity `z`). The star page shows them in a *Kinematics* panel, with |v| and R derived, not in the parameter table. The dashboard draws a Toomre diagram of all stars with U, V, W: galactocentric V against √(U²+W²) (solar motion of Schönrich et al. 2010, v_LSR = 242 km/s) with the 2σ contours (86.5 % iso-density in the Toomre plane) of thin disk, thick disk and halo after Anguiano et al. (2020), computed by AOTS the same way ASTRA computes its contour files (`dash/kinematic_contours.py`).

**Stars not from ASTRA:** export writes their kinematics (`galU`…`galPHalo` with errors), adopted element abundances (`abund_<el>`, `e_abund_<el>`, `abund_<el>_limit`; fixed values are left out) and track values (`trk` with fitId `aots-<pk>`, family „AOTS“) from their parameters; stars from ASTRA get theirs back unchanged through the original.

**Literature:** ASTRA's `bibcodes` (SIMBAD bibliography) are stored as `StarReference` rows (a re-import adds new ones) and listed on the star page with ADS links; export writes them back as `bibcodes`.

**Element abundances:** spectral fits' `abund.c1`/`c2` (`{"FE": {"v", "e", "b", "f"}}`, log n(X)/n_total in GAEL's convention) become parameters `ab_<el>` (`ab_fe`, per component; 24 elements as in ASTRA's `ElementAbundances`). `b` (the grid limit the value is pinned at) becomes the parameter field `limit` (−1 upper limit, lines not detected; +1 lower limit; HDF5 dataset attribute `limit`), `f` (frozen) `fixed`; switched-off elements (≥ 10) are left out. Limits and fixed values are shown („< v“, „(fixed)“) but not used for consensus values. The star's adopted values (`abund_<el>`, `e_abund_<el>`, `abund_<el>_limit`) are imported only when the package has no fit abundances, so the same value does not count twice. The star page shows an *Element abundances* panel: [X/H] = value − solar (the grids' solar values) per component, as a table and as an abundance pattern.

**Spectral fit parameters:** `teff`, `logg`, `he` (dex), `vsini` → `vrot`, `micro` → `vmicro`, `macro` → `vmacro` and `metal` → `mh` become AOTS parameters; `rv` stays in the fit file only (ASTRA's RV points carry it). ASTRA's `metal` is the overall metallicity [M/H] of the SYNTHE models, as is ISIS's `z` (ASTRA passes both on unchanged), so it gets its own parameter (`mh`, „Metallicity [M/H]“) and is not mixed with [Fe/H] (`z`, which also accepts a mass fraction Z and converts it); export writes `mh` back as `metal`, but no longer `z`.

**Fixed parameters:** parameters ASTRA held fixed in a fit have no error (both errors 0, e.g. `micro` 0 or `he` −1). They are imported, because they belong to the fit, but marked: the HDF5 parameter dataset gets the attribute `fixed`, the database parameter the flag `fixed`. AOTS shows them as „v (fixed)“ instead of an error and never uses them for consensus values or derived parameters; on the star page they appear under „Other measurements“, or as the value itself if nothing was measured. The same holds for ASTRA's star-level He without an error.

**SED models:** besides E(B−V), distance and the component parameters, AOTS keeps E(B−V) from the SFD map (`ebvSFD` → `ebv_sfd`) and the angular diameter (`logTheta` → `logtheta`). The component metallicity `z` of ISIS/ASTRA SED fits is [M/H] as well and becomes `mh` (this also applies to ISIS SED files uploaded directly). ASTRA's component status (`teff_st`, `logg_st`, `xi_st`, `z_st`, `he_st`: 0 fitted, 1 prescribed, 2 fixed) is kept: prescribed and fixed values are listed in the CI group attribute `fixed_params` and imported as fixed parameters (see below), so e.g. a T_eff prescribed from spectroscopy does not count twice in the consensus.

**SED photometry:** since package format 1.1 ASTRA ships the star's measured SED photometry as `photometry.sedPoints` (system, passband, magnitude, flux `f` in erg/s/cm²/Å, `l`, ISIS `flag`, …); each SED model may also carry its own `observed` points with residuals.
- *SED fit:* the observed points of the model (else `sedPoints`) go to `DATA/Obs` of the SED file, points with an ISIS flag ≠ 0 (e.g. 8 for photometry of a close neighbour) to `DATA/Obs_flagged`; the plot shows them with the model curve, one legend entry per photometry source (Gaia, 2MASS, …; flagged points hollow). An ISIS SED file counts as a model fit (`fit`) like other fit files. ISIS SED files keep their layout: the plot now also draws `master/sed` as the model (`python manage.py enrich_sedfit_axis_metadata` adds the needed attributes to existing files).
- *Export:* the star's photometry goes out as `sedPoints` in ASTRA's system/passband names (2MASS H, Gaia GBP, PS1 g, …); for stars from ASTRA the original `sedPoints` and `points` come back unchanged and only bands added in AOTS are appended. Packages are written as format 1.2.
- *Star photometry:* `sedPoints` become photometry bands with AOTS ids (`2MASS.H`, `GAIA3.BP`, `PANSTAR.G`, `JOHNSON.V`, …) so the star's SED plot finds their zero points; bands the star already has (Gaia from the catalog, re-imports) are kept, ISIS `box` magnitudes are left out. Export returns `sedPoints` from the original.

**Spectrum origin:** the spectrum page shows where ASTRA got a spectrum from (archive `origin`, `originId`, archive co-add, file, instrument mode and the flat values of `originMeta`), read from the stored original.

## Display of ASTRA fit context

- **Spectral fit plot:** each imported fit stores, besides `model` (and the components), `continuum` (`b_splines`), `telluric` (`b_telluric` × continuum, as ASTRA draws it) and `fit_mask` (datatype `mask` from `b_ignore`: 1 = used, 0 = ignored) in `FITS/<id>/MODEL`. The detail plot shades the ignored runs („Ignored in fit“); continuum and telluric transmission are listed in the legend and shown on click. The small plot shows only data, model and mask. Model series are stored gzip-compressed (with shuffle).
- **Fit selector:** spectral fits are labelled from ASTRA's metadata, e.g. „GAEL · 2 comp. · χ² 244 079 · 2026-09-03 · best · flagged as bad“. ASTRA's `isFlagged` („Flagged as bad“: the fit's RVs are not used) is kept as fit attribute `isFlagged` / `AnalysisFit.is_flagged` and shown in the label. As in ASTRA, „best“ means adopted: the best fit gives the analysis parameters and is shown by default even when flagged; without a best fit the first unflagged one is shown; the full model grid (`modelId`) is the fit's `method` (tooltip) and ASTRA's date its `created`.
- **Spectrum plot:** a tabulated error column (`ERR`, `ERROR`, `FLUX_ERR`, …, or SDSS `ivar`) is drawn as a ±1σ band that follows rebinning (÷√n) and normalization; echelle spectra with orders have none yet.
- **RV plots:** points ASTRA measured on an imported spectrum (`spectrumId` in the RV original) get a ring; hovering names the spectrum, a click opens it. Works for data imported before as well (read from the stored original).
- **Light curves:** ASTRA's user flags (`b_uflag`) become the FITS column `USER_FLAG`; flagged points are drawn hollow as a separate series and left out of the median normalization and the phase binning. Magnitudes (`b_mag`/`b_merr`, e.g. ATLAS) become the FITS columns `MAG`/`MAG_ERR`; the light-curve page then offers a flux/magnitude switch (inverted axis; several curves as offsets from their median magnitude). ASTRA's quality flag (`b_qual`) is kept as column `QUALITY` but not shown yet.

## Round trip: originals

Import keeps each ASTRA object as an `InteropOriginal` (per project): star, photometry container, spectrum, spectral fit, RV curve (points keyed by BJD and component, fits by id), light curve (per source), light-curve fit and SED model. Binary arrays AOTS does not use (error spectra, telluric transmission, masks, flags, magnitudes, …) are stored in an npz file next to it (`interop/originals.py`).

Export overlays the AOTS entry on the original: values AOTS manages win (names, parameters, fits, flags it knows), everything else comes back unchanged. Objects deleted in AOTS are not exported; objects added in AOTS are exported as before. Fields where AOTS only has placeholders keep the original: RV point `id`/`source`/`time`, SED `components`/`objectName`/`isBestFit`/`observed`, the `has…` flags, and an unset RV `t0` (ASTRA states the epoch through `phi`). Light curves go back verbatim while AOTS still has all their points; otherwise AOTS rebuilds them. Gaia values stay star fields (`gmag`, `bp`, `rp`) for stars from ASTRA instead of also becoming photometry points.

Data imported before originals existed is exported as before; importing the package again fills in the originals.

## SB2 (double-lined) radial velocities

ASTRA tags every RV point with `component` (1 = primary, 2 = secondary) and stores the secondary semi-amplitude as `K2` (`K2Err`, `K2ErrUp`/`K2ErrDown`). Both stars share `period`, `ecc`, `omega`, `phi` and `gamma`; the secondary moves in antiphase.

- **Import:** points go to `DATA/measurements` with an extra `component` column (only written when the curve has secondary points, so SB1 files keep the three-column layout). `K` → `k1`, `K2` → `k2`, `gamma` → `v01`.
- **Export:** each point gets `component` from that column; `k2` → `K2`.
- **Plot:** primary and secondary measurements are drawn as separate series.

## RV points, epochs and model curves

- **Statistics:** for each RV curve AOTS computes ΔRV (`delta_rv`, max − min), the mean RV (`rv_mean`, error = standard deviation) and `logp` (log₁₀ of the χ² probability of a constant RV around the 1/σ-weighted mean) from the primary's unflagged points, as ASTRA does.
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
