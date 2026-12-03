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

Open points, by priority (status 2026-12-03; Gaia DR4 is done, see docs/interoperability.md).

**1 – soon**

- [ ] Gaia DR4: verify the archive fetch live once the ESA archive accepts anonymous queries again (it answered HTTP 429 on 2026-12-03); check columns, DR3→DR4 links and magnitude errors against ASTRA for gam02 And.
- [ ] Gaia DR4: proper DR4 zero points / effective wavelengths for `GAIA4.*` (`stars/photometry_bands.py` uses DR3's for the SED flux conversion).
- [ ] Export: do not write the star's photometry as extra `photometry.points` when it came from ASTRA's `sedPoints` (gam02 And: 6 duplicates); export AOTS-native photometry as `sedPoints` (format 1.1) instead of the SED carrier model.
- [ ] Export: declare package format 1.2 (AOTS writes 1.0 but already reads/keeps 1.1 and 1.2 fields).

**2 – next**

- [ ] Evolutionary track fits (format 1.2: star `trk`, `trackFits`): core/envelope/total mass, age, lifetime, age at He exhaustion, central He, EEP with errors as parameters and on the star page (needs a package with a track fit).
- [ ] Gaia astrometry quality on the star page: parallax/proper-motion correlations (`plx_pmra_corr`, …, also fetched from DR4), TESS crowding (`tessCrowdsap`); RUWE is there.
- [ ] Spectral fits: import `macro` (macroturbulence) as a parameter.
- [ ] Literature: add/remove references in AOTS; fetch the SIMBAD bibliography for stars not from ASTRA (AOTS already queries SIMBAD for aliases).

**3 – later**

- [ ] Light curves: show magnitudes (`b_mag`/`b_merr`) as an alternative to flux where ASTRA has them (e.g. ATLAS of other stars; the gam02 And package has none), and ASTRA's quality flag (`b_qual`) besides the user flag (`USER_FLAG`, done)
- [ ] Spectrum plot: error band for echelle spectra with separate orders (1-D spectra have it).
- [ ] Instruments: map the package's `instruments` list to AOTS observatories (packages so far carry none).
- [ ] Export AOTS-native kinematics and element abundances to ASTRA (ASTRA-origin data goes back through the originals already).
- [ ] Dashboard: Toomre diagram from the kinematics parameters.
- [ ] Gaia astrometric orbits (DR4 epoch astrometry): once ASTRA ships them in packages.
- [ ] Star creation from a CSV: Gaia columns are stored as *Gaia DR3* / `GAIA3.*`; let the upload name the release.

**Waiting for input**

- [ ] ISIS photometry flags 2 and 8: meaning (asked the ASTRA developer). If 8 means "not this star", leave such points out of the star photometry (they stay in the SED plot as "flagged").
- [ ] Element abundances: test with a real ASTRA package that has abundances.

## Other

See [docs/api_list_contract.md](docs/api_list_contract.md) for REST list API fields.
