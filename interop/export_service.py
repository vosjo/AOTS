"""Export AOTS data to ASTRA .astra packages."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import numpy as np
from astropy.io import fits
from django.contrib.contenttypes.models import ContentType

from analysis.auxil.fileio import read2dict
from analysis.auxil.multi_fit_hdf5 import get_fit_parameters_dict, is_multi_fit_v2, list_fits
from interop.astra_errors import errors_from_aots_raw, write_astra_param
from interop.rv_export import rv_fits_from_data, rv_points_from_analysis
from interop.sed_export import sed_model_from_analysis
from interop.spectral_export import spectral_fits_from_data
from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.converters.spectrum import COADD_KIND, COADD_SUFFIX
from interop.rv_time import astra_time_json
from analysis.services.parameter_consensus import get_consensus_parameter
from interop.lc_time import astra_native_scale, native_time_to_bjd
from interop.models import InteropOriginal, InteropRecord, InteropSubFitRecord
from interop.originals import load_original, merge_with_original, rv_point_key
from observations.models import LightCurve, Photometry, Spectrum
from stars.models import Identifier, Star
from stars.photometry_bands import BAND_WAVELENGTHS


@dataclass
class ExportOptions:
    include_spectra: bool = True
    include_spectral_fits: bool = True
    include_photometry: bool = True
    include_lightcurves: bool = True
    include_sed_models: bool = True
    include_lc_fits: bool = True
    include_rv: bool = True
    creator_note: str = ''


def _external_id(obj, source=InteropRecord.SOURCE_ASTRA) -> str:
    ct = ContentType.objects.get_for_model(obj)
    record = InteropRecord.objects.filter(
        source=source, content_type=ct, object_id=obj.pk,
    ).first()
    if record:
        return record.external_id
    return str(uuid.uuid4())


# ASTRA star fields of the Gaia bands (per release: GAIA4.G, GAIA3.G, ...).
_GAIA_FIELD_ASTRA = {
    'G': ('gmag', 'e_gmag'),
    'BP': ('bp', 'e_bp'),
    'RP': ('rp', 'e_rp'),
}
_GAIA_BAND_ASTRA = {f'GAIA{n}.{band}': keys for n in (3, 4) for band, keys in _GAIA_FIELD_ASTRA.items()}

_ASTRA_PARAMETERS = (
    ('parallax', 'plx', 'e_plx'),
    ('pmra', 'pmra', 'e_pmra'),
    ('pmdec', 'pmdec', 'e_pmdec'),
    ('plx_pmra_corr', 'plx_pmra_corr', None),
    ('plx_pmdec_corr', 'plx_pmdec_corr', None),
    ('pmra_pmdec_corr', 'pmra_pmdec_corr', None),
)


def _gaia_release_of(star: Star) -> str:
    """DR4 when the star has DR4 Gaia data or a DR4 id, else DR3."""
    from stars.services.gaia_import import gaia_band, star_gaia_ids

    if star_gaia_ids(star).get('DR4') or Photometry.objects.filter(star=star, band=gaia_band('DR4', 'G')).exists():
        return 'DR4'
    return 'DR3'


def _star_catalog_fields(star: Star) -> dict:
    """Map AOTS Gaia photometry/parameters to ASTRA star summary fields (CMD, summary panel)."""
    from stars.services.gaia_import import gaia_band

    data: dict = {}
    release = _gaia_release_of(star)
    for band, (mag_key, err_key) in _GAIA_FIELD_ASTRA.items():
        photo = (
            Photometry.objects.filter(star=star, band=gaia_band(release, band)).first()
            or Photometry.objects.filter(star=star, band__in=[gaia_band(r, band) for r in ('DR4', 'DR3')]).first()
        )
        if photo is None:
            continue
        data[mag_key] = photo.measurement
        if photo.error:
            data[err_key] = photo.error
    if 'bp' in data and 'rp' in data:
        data.setdefault('bp_rp', data['bp'] - data['rp'])
    for pname, value_key, err_key in _ASTRA_PARAMETERS:
        # Gaia astrometry is stored for the system (component 0).
        param = get_consensus_parameter(star=star, name=pname, component=0)
        if param is None:
            continue
        data[value_key] = param.value if err_key is None else param.rvalue()
        if err_key and param.error:
            data[err_key] = param.rerror()
    if data.get('gmag') or data.get('plx'):
        data['hasGaia'] = True
    return data


def _gaia_ids(star: Star) -> dict:
    """
    ASTRA's bare Gaia ids: sourceId of the star's release (DR4 when known),
    sourceIdDr3 for SIMBAD and DR3-keyed tables, gaiaRelease naming sourceId's release.
    """
    from stars.services.gaia_import import star_gaia_ids

    ids = star_gaia_ids(star)
    data: dict = {}
    if ids.get('DR4'):
        data.update(sourceId=ids['DR4'], gaiaRelease='DR4')
    elif ids.get('DR3') or ids.get('unknown'):
        data.update(sourceId=ids.get('DR3') or ids['unknown'], gaiaRelease='DR3')
    if ids.get('DR3'):
        data['sourceIdDr3'] = ids['DR3']
    return data


def _star_identifiers(star: Star) -> dict:
    data = {
        'id': _external_id(star),
        'alias': star.name,
        'ra': star.ra,
        'dec': star.dec,
    }
    for ident in Identifier.objects.filter(star=star):
        name = ident.name
        if name.startswith('TIC '):
            data['tic'] = name.replace('TIC ', '').strip()
        elif name.startswith('J') and len(name) > 10:
            data['jname'] = name
    data.update(_gaia_ids(star))
    data.update(_star_catalog_fields(star))
    bibcodes = list(star.references.values_list('bibcode', flat=True))
    if bibcodes:
        data['bibcodes'] = bibcodes
    # Stars from ASTRA get these back through their original; AOTS stars get them from their parameters.
    if load_original(star.project, InteropOriginal.KIND_STAR, data['id']) is None:
        data.update(_native_star_values(star))
    return data


# AOTS kinematics parameter -> ASTRA star key (errors: <key with E>, ...Up, ...Down).
_KINEMATIC_FIELDS = {
    'gal_u': 'galU', 'gal_v': 'galV', 'gal_w': 'galW',
    'gal_x': 'galX', 'gal_y': 'galY', 'gal_z': 'galZ',
    'p_thin': 'galPThin', 'p_thick': 'galPThick', 'p_halo': 'galPHalo',
}
# AOTS track parameter -> ASTRA StarTrackSummary starKey (inverse of the import map).
_TRACK_KEYS = {
    'm_core': 'core_mass', 'm_env': 'env_mass', 'm_track': 'mass', 'age': 'age',
    'age_max': 'age_max', 'age_he0': 'age_he0', 'y_c': 'he_c', 'eep': 'eep',
}


def _errors(param) -> tuple[float, float | None, float | None]:
    """Symmetric error plus up/down when the two differ (ASTRA's convention)."""
    err_l, err_u = float(param.error_l or 0), float(param.error_u or 0)
    if abs(err_l - err_u) > 1e-12 * max(abs(err_l), abs(err_u), 1.0):
        return 0.5 * (err_l + err_u), err_u, err_l
    return err_u, None, None


def _native_star_values(star: Star) -> dict:
    """Kinematics, adopted element abundances and track values of a star not imported from ASTRA."""
    from analysis.models.elements import ELEMENTS
    from stars.services.abundances import _shown_parameter

    data: dict = {}
    for name, key in _KINEMATIC_FIELDS.items():
        param = get_consensus_parameter(star, name, component=0)
        if param is None:
            continue
        err, up, down = _errors(param)
        error_key = key.replace('gal', 'galE', 1)
        data[key] = param.value
        data[error_key] = err
        if up is not None:
            data[f'{error_key}Up'], data[f'{error_key}Down'] = up, down

    for element in ELEMENTS:
        param, _is_consensus = _shown_parameter(star, element.parameter, 1)
        if param is None or param.fixed:   # ASTRA's star abundances have no "fixed" state
            continue
        data[f'abund_{element.suffix}'] = param.value
        data[f'e_abund_{element.suffix}'] = _errors(param)[0]
        data[f'abund_{element.suffix}_limit'] = param.limit

    values = {}
    for name, key in _TRACK_KEYS.items():
        param = get_consensus_parameter(star, name, component=1)
        if param is not None:
            err, up, down = _errors(param)
            values[key] = [param.value, err, up, down]
    if values:
        data['trk'] = {
            'fitId': f'aots-{star.pk}', 'family': 'AOTS', 'plane': '', 'stale': False,
            'inRegion': -1, 'bounded': '', 'inputs': '', 'values': values,
        }
    return data


def _photo_wavelength(photo: Photometry) -> float:
    if photo.wavelength:
        return float(photo.wavelength)
    return float(BAND_WAVELENGTHS.get(photo.band, 0.0))


# AOTS survey prefix -> ASTRA/ISIS photometric system (inverse of
# interop.converters.sed.astra_band_id); ISIS names PS1 and SDSS bands in lower case.
_SED_SYSTEMS = {
    '2MASS': '2MASS', 'GAIA2': 'Gaia', 'GAIA3': 'Gaia', 'GAIA4': 'Gaia', 'PANSTAR': 'PS1', 'SDSS': 'SDSS',
    'GALEX': 'GALEX', 'WISE': 'WISE', 'APASS': 'APASS', 'SKYMAP': 'SkyMapper', 'JOHNSON': 'Johnson',
    'HIPPARCOS': 'Hipparcos',
}
_LOWER_CASE_BANDS = frozenset({'PS1', 'SDSS'})
_GAIA_PASSBANDS = {'BP': 'GBP', 'RP': 'GRP'}
_GAIA_CATALOGS = {'GAIA2': 'I/345/gaia2', 'GAIA3': 'I/355/gaiadr3', 'GAIA4': 'gaiadr4.gaia_source'}


def _photo_to_sed_point(photo: Photometry) -> dict:
    """ASTRA SEDPhotometryPoint JSON (package format 1.1 sedPoints / SED observed points)."""
    survey, _dot, band = photo.band.partition('.')
    system = _SED_SYSTEMS.get(survey.upper(), survey if band else (photo.source or 'AOTS'))
    passband = band or photo.band
    if system == 'Gaia':
        passband = _GAIA_PASSBANDS.get(passband.upper(), passband)
    elif system in _LOWER_CASE_BANDS:
        passband = passband.lower()
    wl = _photo_wavelength(photo)
    point = {
        'passband': passband,
        'system': system,
        'mag': photo.measurement,
        'magErr': photo.error,
        'type': 'magnitude',
        'flag': 0,
    }
    if survey.upper() in _GAIA_CATALOGS:
        point['vizier'] = _GAIA_CATALOGS[survey.upper()]
    if wl > 0:
        point['l'] = wl
    return point


def _sed_points(project, star_json: dict, photos: list[Photometry]) -> list[dict]:
    """
    The star's SED photometry for ASTRA (format 1.1 sedPoints): ASTRA's own
    points come back unchanged, AOTS adds the bands they do not cover.
    """
    from interop.import_service import _photometry_band

    original = load_original(project, InteropOriginal.KIND_PHOTOMETRY, star_json['id'])
    points = list((original.payload.get('sedPoints') if original else None) or [])
    covered = {_photometry_band(point) for point in points if isinstance(point, dict)}
    points += [_photo_to_sed_point(photo) for photo in photos if photo.band not in covered]
    return points



def _column_lookup(table) -> dict[str, str]:
    names = getattr(table, 'columns', None)
    if names is None:
        return {}
    return {name.upper(): name for name in names.names}


def _lightcurve_arrays(lc: LightCurve) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, int]:
    """Return native time, BJD, flux, flux error, and ASTRA time-scale byte from FITS."""
    data = fits.getdata(lc.lcfile.path)
    columns = _column_lookup(data)
    time_key = columns.get('TIME') or columns.get('BJD')
    flux_key = columns.get('PDCSAP_FLUX') or columns.get('FLUX')
    if not time_key or not flux_key:
        raise ValueError(f'Unsupported light-curve columns in {lc.lcfile.path}')

    native = np.asarray(data[time_key], dtype=float)
    flux = np.asarray(data[flux_key], dtype=float)
    err_key = columns.get('PDCSAP_FLUX_ERR') or columns.get('FLUX_ERR')
    if err_key is not None:
        err = np.asarray(data[err_key], dtype=float)
    else:
        err = np.zeros(len(flux), dtype=float)
    if len(err) != len(flux):
        err = np.zeros(len(flux), dtype=float)
    telescope = lc.telescope or ''
    instrument = lc.instrument or ''
    fits_path = lc.lcfile.path
    bjd = native_time_to_bjd(
        native,
        telescope=telescope,
        instrument=instrument,
        fits_path=fits_path,
    )
    scale = astra_native_scale(
        native,
        telescope=telescope,
        instrument=instrument,
        fits_path=fits_path,
    )
    return native, bjd, flux, err, scale


def _lc_source_and_filter(lc: LightCurve) -> tuple[str, str]:
    """
    ASTRA source and filter of an AOTS light curve.

    AOTS keeps one light curve per filter; ASTRA one per source with per-point
    filters. Curves imported from ASTRA carry both in their interop id
    (``<star>:lc:<source>[:<filter>]``); other curves use their passband.
    """
    record = InteropRecord.objects.filter(
        source=InteropRecord.SOURCE_ASTRA,
        content_type=ContentType.objects.get_for_model(lc),
        object_id=lc.pk,
        external_id__contains=':lc:',
    ).first()
    passband = lc.passband if lc.passband not in ('', 'UK') else ''
    if record is not None:
        source, _, filter_name = record.external_id.split(':lc:', 1)[1].partition(':')
        return source, filter_name or passband or source
    source = passband or f'lc-{lc.pk}'
    return source, source


def _lightcurve_entry(members: list[tuple[LightCurve, str]], bp: BlobPool) -> dict | None:
    """Merge the AOTS light curves of one ASTRA source into one ASTRA light curve."""
    filters: list[str] = []
    columns: dict[str, list[np.ndarray]] = {k: [] for k in ('val', 'bjd', 'flux', 'ferr', 'scale', 'fidx')}
    for lc, filter_name in members:
        try:
            native, bjd, flux, err, scale = _lightcurve_arrays(lc)
        except Exception:
            continue
        if filter_name not in filters:
            filters.append(filter_name)
        n = len(flux)
        columns['val'].append(native.ravel())
        columns['bjd'].append(bjd.ravel())
        columns['flux'].append(flux.ravel())
        columns['ferr'].append(err.ravel())
        columns['scale'].append(np.full(n, scale, dtype=np.uint8))
        columns['fidx'].append(np.full(n, filters.index(filter_name), dtype=np.uint8))
        InteropRecord.objects.get_or_create(
            source=InteropRecord.SOURCE_ASTRA,
            external_id=_external_id(lc),
            content_type=ContentType.objects.get_for_model(lc),
            defaults={'object_id': lc.pk},
        )
    if not filters:
        return None
    merged = {key: np.concatenate(parts) for key, parts in columns.items()}
    order = np.argsort(merged['bjd'], kind='stable')
    merged = {key: values[order] for key, values in merged.items()}
    return {
        'n': int(len(order)),
        'b_val': bp.add_doubles(list(map(float, merged['val']))),
        'b_scale': bp.add_bytes(merged['scale'].tobytes()),
        'b_bjd': bp.add_doubles(list(map(float, merged['bjd']))),
        'b_flux': bp.add_doubles(list(map(float, merged['flux']))),
        'b_ferr': bp.add_doubles(list(map(float, merged['ferr']))),
        'b_fidx': bp.add_bytes(merged['fidx'].tobytes()),
        'filters': filters,
    }


def export_astra_package(project, star_ids: list[int], options: ExportOptions | None = None) -> bytes:
    opts = options or ExportOptions()
    bp = BlobPool()
    stars_out = []

    star_qs = Star.objects.filter(project=project, pk__in=star_ids)
    for star in star_qs:
        star_json = _star_identifiers(star)
        spectra_out = []

        if opts.include_spectra:
            for spec in Spectrum.objects.filter(star=star, project=project):
                spec_id = _external_id(spec)
                try:
                    wave, flux, header = spec.get_spectrum()
                except Exception:
                    continue
                entry = {
                    'id': spec_id,
                    'instrument': spec.instrument or '',
                    'b_wl': bp.add_doubles(list(map(float, wave.flatten()))),
                    'b_flux': bp.add_doubles(list(map(float, flux.flatten()))),
                    'fits': [],
                }
                if spec.hjd and spec.hjd > 2_400_000:
                    entry['time'] = astra_time_json(spec.hjd)
                    if spec.exptime and spec.exptime > 0:
                        entry['time']['exp'] = spec.exptime
                # Master spectra (incl. imported ASTRA co-adds) are no epochs in ASTRA.
                instrument = entry['instrument']
                if spec.master or instrument.endswith(COADD_SUFFIX):
                    entry['derivedKind'] = COADD_KIND
                    entry['instrument'] = instrument.removesuffix(COADD_SUFFIX)
                if opts.include_spectral_fits:
                    for analysis in Analysis.objects.filter(
                        star=star, spectrum=spec, category=AnalysisCategory.SPECTRAL_FIT,
                    ):
                        entry['fits'].extend(
                            merge_with_original(fit, project, InteropOriginal.KIND_SPECTRAL_FIT, bp)
                            for fit in _analysis_to_spectral_fits(analysis, bp)
                        )
                # Times come from the spectrum header; the original keeps ASTRA's scale and exposure.
                spectra_out.append(merge_with_original(
                    entry, project, InteropOriginal.KIND_SPECTRUM, bp, prefer_original=('time',),
                ))

        photometry_out: dict = {
            'lightcurves': {},
            'sedModels': [],
            'lcFits': {},
        }
        star_photos: list[Photometry] = []
        if opts.include_photometry:
            # ASTRA keeps Gaia as star fields (gmag, bp, rp); as SED points only
            # for stars that did not come from ASTRA.
            star_original = load_original(project, InteropOriginal.KIND_STAR, star_json['id'])
            gaia_as_fields = star_original is not None and star_original.payload.get('gmag') is not None
            star_photos = [
                photo for photo in Photometry.objects.filter(star=star)
                if not (gaia_as_fields and photo.band in _GAIA_BAND_ASTRA)
            ]
            # Format 1.1: the measured SED photometry is photometry.sedPoints.
            # The general "points" list is ASTRA's own (kept from the original).
            sed_points = _sed_points(project, star_json, star_photos)
            if sed_points:
                photometry_out['sedPoints'] = sed_points

        if opts.include_lightcurves:
            by_source: dict[str, list[tuple[LightCurve, str]]] = {}
            for lc in LightCurve.objects.filter(star=star, project=project).order_by('pk'):
                source, filter_name = _lc_source_and_filter(lc)
                by_source.setdefault(source, []).append((lc, filter_name))
            for source, members in by_source.items():
                entry = _lightcurve_from_original(project, source, members, bp) or _lightcurve_entry(members, bp)
                if entry is not None:
                    photometry_out['lightcurves'][source] = entry

        if opts.include_sed_models:
            observed_for_sed = (
                [_photo_to_sed_point(photo) for photo in star_photos]
                if star_photos
                else None
            )
            sed_analyses = Analysis.objects.filter(star=star, category=AnalysisCategory.SED_FIT)
            sed_count = sed_analyses.count()
            for analysis in sed_analyses:
                sed_entry = sed_model_from_analysis(
                    analysis,
                    bp,
                    external_id=_external_id(analysis),
                    observed_points=observed_for_sed,
                )
                if sed_entry:
                    # AOTS keeps no best flag for single-file SED fits: a star's only SED is its best.
                    sed_entry['isBestFit'] = bool(analysis.is_best_fit) or sed_count == 1
                    photometry_out['sedModels'].append(merge_with_original(
                        sed_entry, project, InteropOriginal.KIND_SED_MODEL, bp,
                        prefer_original=('components', 'objectName', 'isBestFit', 'observed'),
                    ))

        if opts.include_lc_fits:
            for analysis in Analysis.objects.filter(star=star, category=AnalysisCategory.LIGHTCURVE_FIT):
                if analysis.lightcurve_id:
                    source, filter_name = _lc_source_and_filter(analysis.lightcurve)
                else:
                    source, filter_name = f'lc-fit-{analysis.pk}', ''
                photometry_out['lcFits'].setdefault(source, [])
                for lc_entry in _analysis_to_lc_fits(analysis, bp):
                    if filter_name:
                        lc_entry['filter'] = filter_name
                    photometry_out['lcFits'][source].append(
                        merge_with_original(lc_entry, project, InteropOriginal.KIND_LC_FIT, bp),
                    )

        if opts.include_photometry or opts.include_lightcurves or opts.include_sed_models or opts.include_lc_fits:
            star_json['photometry'] = merge_with_original(
                photometry_out, project, InteropOriginal.KIND_PHOTOMETRY, bp, external_id=star_json['id'],
            )

        if opts.include_rv:
            rv_analysis = Analysis.objects.filter(star=star, category=AnalysisCategory.RV_CURVE).first()
            if rv_analysis:
                star_json['rv'] = _analysis_to_rv(rv_analysis, bp, project)

        if spectra_out:
            star_json['spectra'] = spectra_out
        # Catalog values, kinematics, flags, bibcodes, … AOTS does not manage.
        # has* flags summarise ASTRA's own data, which ASTRA recomputes anyway.
        stars_out.append(merge_with_original(
            star_json, project, InteropOriginal.KIND_STAR, bp,
            prefer_original=('hasGaia', 'hasTess', 'hasAtlas', 'hasZtf', 'hasBlackgem'),
        ))

    return write_astra_package(
        stars_out,
        blob_pool=bp,
        creator_note=opts.creator_note,
        created_by='AOTS',
    )


def _analysis_to_spectral_fits(analysis: Analysis, bp: BlobPool) -> list[dict]:
    try:
        data = read2dict(analysis.datafile.path)
    except Exception:
        return []
    external_ids = dict(
        InteropSubFitRecord.objects.filter(
            analysis=analysis, source=InteropSubFitRecord.SOURCE_ASTRA,
        ).values_list('fit_id', 'external_id')
    )
    return spectral_fits_from_data(
        data,
        bp,
        legacy_id=_external_id(analysis),
        legacy_is_best=analysis.is_best_fit,
        external_ids=external_ids,
    )


# AOTS light-curve fit parameter -> (ASTRA value key, ASTRA error key).
_LC_FIT_EXPORT_MAP = {
    'p': ('period', 'periodErr'),
    'q': ('q', 'qErr'),
    'incl': ('incl', 'inclErr'),
    'rrel1': ('r1', 'r1Err'),
    'rrel2': ('r2', 'r2Err'),
    'r1': ('r1', 'r1Err'),     # fits imported before the rename
    'r2': ('r2', 'r2Err'),
    'vscale': ('vscale', 'vscaleErr'),
    't1': ('t1', 't1Err'),
    't2': ('t2', 't2Err'),
    't0': ('t0BJD', 't0BJDErr'),
}


def _apply_lc_fit_parameters(entry: dict, params) -> None:
    if not isinstance(params, dict):
        return
    for key, (val_key, err_key) in _LC_FIT_EXPORT_MAP.items():
        if key not in params:
            continue
        value, err_l, err_u = errors_from_aots_raw(params[key])
        write_astra_param(
            entry,
            value_key=val_key,
            err_key=err_key,
            value=value,
            err_l=err_l,
            err_u=err_u,
        )


def _analysis_to_lc_fits(analysis: Analysis, bp: BlobPool) -> list[dict]:
    """One ASTRA LC fit per FITS/<fit_id> of a container (legacy files: one)."""
    legacy = {
        'id': _external_id(analysis),
        'isBestFit': analysis.is_best_fit,
        'label': analysis.name,
    }
    try:
        data = read2dict(analysis.datafile.path)
    except Exception:
        return [legacy]
    if not is_multi_fit_v2(data, 'lightcurve_fit'):
        _apply_lc_fit_parameters(legacy, data.get('PARAMETERS', {}))
        return [legacy]

    external_ids = dict(
        InteropSubFitRecord.objects.filter(
            analysis=analysis, source=InteropSubFitRecord.SOURCE_ASTRA,
        ).values_list('fit_id', 'external_id')
    )
    entries = []
    for fit_meta in list_fits(data, category='lightcurve_fit'):
        fit_id = fit_meta['id']
        entry = {
            'id': external_ids.get(fit_id) or fit_id,
            'isBestFit': fit_meta['is_best_fit'],
            'label': fit_meta.get('label') or analysis.name,
        }
        _apply_lc_fit_parameters(
            entry, get_fit_parameters_dict(data, fit_id, category='lightcurve_fit'),
        )
        entries.append(entry)
    return entries


def _analysis_to_rv(analysis: Analysis, bp: BlobPool, project) -> dict:
    path = analysis.datafile.path
    data = read2dict(path)
    entry = {
        'id': _external_id(analysis),
        'points': rv_points_from_analysis(analysis),
        'fits': rv_fits_from_data(data, hdf5_path=path),
    }
    original = load_original(project, InteropOriginal.KIND_RV, entry['id'])
    if original is None:
        return entry
    points, fits = original.payload.get('points') or {}, original.payload.get('fits') or {}
    merged_points = []
    for point in entry['points']:
        known = points.get(rv_point_key(point['time']['bjd'], point.get('component') or 1))
        # Ids, provenance (source, rvSource, spectrum links) and ASTRA's time object
        # are only placeholders on the AOTS side.
        merged_points.append(
            _merge_dict(known, point, prefer_original=('id', 'source', 'time')) if known else point,
        )
    merged_fits = []
    for fit in entry['fits']:
        known = fits.get(fit['id'])
        if not known:
            merged_fits.append(fit)
            continue
        # ASTRA leaves t0 unset and states the epoch through phi (exported
        # from AOTS' t0); keep it unset rather than introducing a new value.
        keep = _RV_T0_KEYS if not known.get('t0') else ()
        merged_fits.append(_merge_dict(known, fit, prefer_original=keep))
    return original.merge(
        dict(entry, points=merged_points, fits=merged_fits), bp, skip=('points', 'fits'),
    )


_RV_T0_KEYS = ('t0', 't0Err', 't0ErrUp', 't0ErrDown')


def _merge_dict(original: dict, entry: dict, prefer_original: tuple[str, ...] = ()) -> dict:
    """Blob-free original object (RV point/fit) overlaid with the AOTS entry."""
    merged = {k: v for k, v in original.items() if k not in entry or k in prefer_original}
    for key, value in entry.items():
        if key not in prefer_original or key not in original:
            merged[key] = value
        elif isinstance(value, dict) and isinstance(original[key], dict):
            merged[key] = {**value, **original[key]}   # e.g. time: ASTRA's keys win
    return merged


def _lightcurve_from_original(project, source: str, members, bp: BlobPool) -> dict | None:
    """
    The imported ASTRA light curve, if AOTS still has all of its points.

    AOTS cannot edit light-curve points, so then the original (native time
    scale, MJD, magnitudes, quality and user flags) is exact; a changed point
    count means curves were removed or added and AOTS rebuilds the entry.
    """
    external_ids = InteropRecord.objects.filter(
        source=InteropRecord.SOURCE_ASTRA,
        content_type=ContentType.objects.get_for_model(LightCurve),
        object_id__in=[lc.pk for lc, _ in members],
        external_id__contains=':lc:',
    ).values_list('external_id', flat=True)
    prefixes = {ext.split(':lc:', 1)[0] for ext in external_ids}
    if len(prefixes) != 1:
        return None
    original = load_original(project, InteropOriginal.KIND_LIGHTCURVE, f'{prefixes.pop()}:lc:{source}')
    if original is None:
        return None
    try:
        n_points = sum(len(fits.getdata(lc.lcfile.path)) for lc, _ in members)
    except Exception:
        return None
    if n_points != original.payload.get('n'):
        return None
    return original.restore(original.payload, bp)
