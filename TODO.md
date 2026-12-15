# Backlog

## Bulk downloads / uploads (Celery)

**Done:**

- `POST /api/observations/bulk-download/start/` + `GET …/bulk-download/<task_id>/file/`
- Download kinds: `processed`, `raw`, `rawspecfiles`, `lightcurves`, `analyses`
- Task ownership + Redis cache in production (`CACHE_URL` / broker DB `1`)
- List UIs use shared `bulk_download.js` (no browser-side JSZip)
- TTL: `BULK_DOWNLOAD_TTL_SECONDS`, `manage.py cleanup_bulk_downloads`, Celery Beat schedule
- Delete ZIP after successful download when `BULK_DOWNLOAD_DELETE_AFTER_SEND=True`
- Bulk upload: `POST api-spec-upload/?async=1` enqueues `process_bulk_upload_task`

- Frontend rewrite: unified progress UI across list pages (`BulkDownloadProgress.vue` + `useBulkDownload`)

## Analysis model refactor

**Done:**

- Renamed `DataSet` → `Analysis` (API `/api/analysis/analyses/`, SPA, legacy UI, bulk kind `analyses`)
- Removed unused `DataTable` model
- Unified AVG parameter sources on `ParameterSource` with `kind=average` per project (`get_or_create_avg_source`)
- **Stufe A.3:** `DataSource` → `ParameterSource`; `Parameter.parameter_source` replaces `data_source`
- **Stufe B:** `Analysis` is a standalone model (no MTI); HDF5 parameters use `Parameter.analysis`; catalog/AVG parameters use `Parameter.parameter_source`

**Breaking API changes (release):**

- Parameter responses expose `parameter_source` (object with `pk`, `name`) and `analysis` (pk) instead of `data_source`

## Analysis cleanup (architecture)

- [x] **Release 1:** plotting/ingestion services, `calculate_r` fix, project scoping, tests
- [x] **Release 2:** `parameter_averaging` / `parameter_derivation` services, `analysis_history`, `read_analyses` imports
- [x] **Parameter I/O:** domain bookkeeping (AVG sync, derived refresh) via `analysis/services/parameter_io.py` at API, ingestion, star edit, and scripts — not Django signals on `Parameter`/`DerivedParameter`
- [x] **Star I/O:** primary identifier bookkeeping via `stars/services/star_io.py` at API, ingestion, observation upload, and scripts — not Django signals on `Star`
- [x] **Release 3:** PK column `id`, flatten AVG MTI (`ParameterSource.kind`), upload path `analyses/`, `relocate_analysis_files` + `cleanup_orphan_analysis_sources` commands
- [x] **Release 4:** remove legacy views/templates/JS — SPA is the only user interface

## Parameter consensus (Konsens-Schicht)

**Done:**

- `ParameterConsensusPolicy` per project (rules: weighted average, preferred source, preferred analysis category, source priority, latest)
- `analysis/services/parameter_consensus.py` — `resolve_consensus`, `get_consensus_parameter`, materialized AVG cache with `consensus_provenance`
- Default policies per project from `consensus_defaults.py` (Gaia source priority, RV/spectral/SED categories, wildcard `*` fallback); seeded on project create + migration 0022
- Project settings UI: `/w/<slug>/settings/consensus/`; API `/api/analysis/consensus-policies/<slug>/`
- Consumers use consensus facade (summary, plotter, HRD, derivation) — not raw `average=True` in application code
- Gaia DR3 import service (`stars/services/gaia_import.py`): photometry + astrometry + derived `mag` / `bp_rp` / `absolute_g_mag` as catalog parameters; SPA buttons + Celery bulk task
- Photometry band registry (`stars/photometry_bands.py`): unified passband definitions; VizieR fetch excludes Gaia (use Gaia DR3 import); SKYMAP U/V/B

**Later:**

- [x] HRD (`dash/plotting.py`): photometry reads removed; axis values via `get_consensus_parameter()` only
- [x] Parameter overview: compact Value column + expandable „Other measurements“
- [ ] Per-star policy overrides (optional)
- [x] Weighted average: inverse-variance mean and combined uncertainty (`parameter_averaging.calculate_average`)
- [x] Asymmetric errors are stored (`error_l`/`error_u`), ingested in the right order and shown as `v +u/−l` (`format_value_with_errors`)
- [x] Asymmetric errors for derived parameters: inputs sampled from split normals, value at the central inputs, errors from the 16th/84th percentiles, unphysical samples dropped (`parameter_derivation.propagate`)
- [x] Inclination `incl` and the parameters it enables: dynamical masses `mdyn1`/`mdyn2`, companion mass `mcomp2`, semi-major axis `a`; missing derived parameters are created once their inputs arrive (`parameter_io.create_missing_derived`)
- [x] Identical measurements (same value, errors, unit) count once in the consensus, e.g. the tied parameters of an ASTRA fit over several spectra, stored on each spectrum (`parameter_consensus._distinct_measurements`)
- [ ] Weighted-average consensus combines asymmetric errors into one symmetric error (single-source consensus keeps both); define a rule for asymmetric inputs

See [docs/architecture.md](docs/architecture.md) for domain models, service layers, and I/O conventions.

## Dashboard Starmap

**Done:**

- Coordinate service (`stars/services/starmap.py`): bulk queries, Aitoff projection, consensus parallax, downsampling
- API: `GET /api/dash/<slug>/starmap/` (cached Bokeh embed + optional `?format=json`); large projects via Celery
- Redis cache + `Project.starmap_cache_version`; interactive Bokeh map with pan/zoom, click → star detail

**Later:**

- [ ] Aladin-lite overlay mode for contextual DSS view around selected star (complement to all-sky Bokeh map)

## ASTRA interop

Open points, by priority (status 2026-12-04). Details of what is done: docs/interoperability.md.

**Done (2026-12-13, later):** CSV star upload names the Gaia release of its Gaia columns (dialog choice, `gaia_release` column per row; DR4 by default, also for API calls); optional CSV columns (`sp_type`, `JNAME`, parallax/proper motion) no longer required; Gaia archive answers that are not CSV (HTML/error pages with status 200) reported as archive errors (queue-full page retried); parallax from CSVs stored in mas; light-curve magnitudes (`MAG`/`MAG_ERR` from ASTRA's `b_mag`/`b_merr`, flux/magnitude switch on the light-curve page, Δmag for several curves).

**Done (2026-12-13):** export of kinematics, adopted element abundances and track values of stars not imported from ASTRA (`galU`…, `abund_<el>`, `trk`; ASTRA stars keep theirs through the originals); Toomre diagram on the dashboard (galactocentric V vs √(U²+W²), 2σ contours of thin disk, thick disk and halo computed from Anguiano et al. 2020 as in ASTRA, `dash/kinematic_contours.py`).

**Done (2026-12-12):** CDS-independent catalogue access (`stars/services/cds.py`), after CDS's SIMBAD and VizieR hosts were down for days: VizieR photometry goes to the CDS, CfA and IDIA mirrors (the working one is remembered; "not reachable" is reported instead of "no photometry found"); names, star creation and SIMBAD aliases resolve through Sesame (CDS or the VizieR mirrors, under 2 s) and fall back to SIMBAD TAP on simbad.cds.unistra.fr / simbad.harvard.edu, queried directly (astroquery's Simbad client needs a capabilities endpoint the mirror does not serve); the bibliography fetch uses the same SIMBAD client.

**Done (2026-12-03/04):** Gaia DR4 as AOTS's Gaia release (fetch from the ESA archive, verified live for gam02 And: its id changed in DR4 and is resolved through `dr3_neighbourhood`); DR4 zero points and pivot wavelengths (`GAIA4.*`, from the DR4 photometric system v3.5); export writes SED photometry as `sedPoints` without duplicate `points` and declares format 1.2 (round trip of the 1.2 test package without differences); macroturbulence `vmacro`; editable references with SIMBAD bibliography fetch; data-quality panel (RUWE, Gaia correlations, TESS CROWDSAP); evolutionary track fits (`trk`) as parameters and star-page panel; export of Gaia astrometry of AOTS stars (was looked up as component 1 and never written).

**1 – soon**

- [ ] Evolutionary track fits: check with a real ASTRA package that has a track fit (implemented from ASTRA's StarTrackSummary / TrackFitRecord JSON only).

**2 – next**

- [ ] Gaia DR4 astrometric orbits: ASTRA 0.12 keeps the adopted orbit as star columns `astrom_*` (P, e, T_p, a0, i, ω, Ω, parallax, mass function, ΔBIC, transit count) but does not put them into packages yet; once it does, import them (inclination → `incl`, enabling dynamical masses). Joint astrometry + RV solutions already arrive as eccentric RV fits.
- [ ] `GAIA4.RVS`: the DR4 documentation (cu6spe, G_RVS zero point) describes the calibration but gives no zero point value; add the band once the value is known.

**3 – later**

- [ ] Light curves: show ASTRA's quality flag (`b_qual`, stored as FITS column `QUALITY`); its meaning depends on the archive (e.g. TESS bitmask), check with real data first.
- [ ] Spectrum plot: error band for echelle spectra with separate orders (1-D spectra have it); needs an example of an echelle format that carries per-order errors.
- [ ] Instruments: map the package's `instruments` list to AOTS observatories (packages so far carry none).

**Waiting for input**

- [ ] ISIS photometry flags 2 and 8: meaning (asked the ASTRA developer). If 8 means "not this star", leave such points out of the star photometry (they stay in the SED plot as "flagged").
- [ ] Element abundances: test with a real ASTRA package that has abundances.

## Other

See [docs/api_list_contract.md](docs/api_list_contract.md) for REST list API fields.
