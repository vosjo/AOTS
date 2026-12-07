"""Import ASTRA .astra packages into AOTS."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field

from django.contrib.contenttypes.models import ContentType
from django.core.files import File
from django.db import transaction

from analysis.categories import AnalysisCategory
from analysis.models import Analysis, Parameter
from analysis.services.fit_contribution import FitContributionError, contribute_to_parent
from analysis.models import ParameterSource
from analysis.services import parameter_io
from interop.astra_errors import err_bounds_from_astra, finite_astra_value
from interop.astra_package import read_astra_package
from interop.converters import lc_fit, rv, sed, spectral_fit, spectrum, lightcurve
from interop.models import InteropImportBatch, InteropOriginal, InteropRecord, InteropSubFitRecord
from interop.originals import rv_point_key, store_original
from interop.star_match import apply_identifiers, match_star
from observations.models import LightCurve, Photometry, SpecFile, Spectrum
from stars.models import Star
from stars.photometry_bands import BAND_WAVELENGTHS
from stars.services import star_io


@dataclass
class ImportResult:
    created_stars: int = 0
    updated_stars: int = 0
    created_spectra: int = 0
    created_lightcurves: int = 0
    created_analyses: int = 0
    warnings: list[str] = field(default_factory=list)


def _rv_original(rv_container: dict) -> dict:
    """RV container with points and fits keyed for matching on export."""
    points = {}
    for point in rv_container.get('points') or []:
        time = point.get('time') or {}
        bjd = time.get('bjd') if isinstance(time, dict) else None
        if bjd is not None:
            points[rv_point_key(bjd, point.get('component') or 1)] = point
    fits = {fit.get('id'): fit for fit in rv_container.get('fits') or [] if fit.get('id')}
    return dict(rv_container, points=points, fits=fits)


def _link_record(batch, source, external_id, obj):
    ct = ContentType.objects.get_for_model(obj)
    InteropRecord.objects.update_or_create(
        source=source,
        external_id=external_id,
        content_type=ct,
        defaults={'object_id': obj.pk, 'import_batch': batch},
    )


def _import_fit_to_container(
    project,
    star,
    path,
    category,
    *,
    batch,
    external_id,
    is_best_fit=False,
    spectrum_obj=None,
    lightcurve_obj=None,
    user=None,
    passband: str = '',
    warnings: list[str] | None = None,
):
    if external_id and InteropSubFitRecord.objects.filter(
        source=InteropSubFitRecord.SOURCE_ASTRA, external_id=external_id,
    ).exists():
        if warnings is not None:
            warnings.append(f'{star.name}: {category} {external_id} already imported, skipped.')
        return None
    try:
        container, fit_id = contribute_to_parent(
            project=project,
            category=category,
            user=user,
            upload_path=path,
            star=star,
            spectrum=spectrum_obj,
            lightcurve=lightcurve_obj,
            external_id=external_id,
            set_as_best=is_best_fit,
            skip_permissions=True,
        )
    except (FitContributionError, ValueError) as exc:
        # Fits already imported (re-import) or files that cannot join an
        # existing container (e.g. ISIS SED) are skipped, not fatal.
        if isinstance(exc, ValueError) and 'already exists' not in str(exc):
            raise
        if warnings is not None:
            warnings.append(f'{star.name}: {category} fit {external_id} skipped ({exc}).')
        return None
    if external_id:
        _link_record(batch, InteropRecord.SOURCE_ASTRA, external_id, container)
        InteropSubFitRecord.objects.update_or_create(
            source=InteropSubFitRecord.SOURCE_ASTRA,
            external_id=external_id,
            defaults={
                'analysis': container,
                'fit_id': fit_id,
                'import_batch': batch,
            },
        )
    return container


def _create_analysis_from_path(
    project,
    star,
    path,
    category,
    *,
    batch,
    external_id,
    is_best_fit=False,
    spectrum_obj=None,
    lightcurve_obj=None,
    user=None,
    warnings: list[str] | None = None,
):
    return _import_fit_to_container(
        project, star, path, category,
        batch=batch,
        external_id=external_id,
        is_best_fit=is_best_fit,
        spectrum_obj=spectrum_obj,
        lightcurve_obj=lightcurve_obj,
        user=user,
        warnings=warnings,
    )


def _parameter_source(project, name='ASTRA import'):
    obj, _ = ParameterSource.objects.get_or_create(project=project, name=name, defaults={})
    return obj


def _photometry_band(point: dict) -> str | None:
    passband = str(point.get('passband') or point.get('filter') or point.get('band') or '').strip()
    if not passband:
        return None
    if '.' in passband:   # already an AOTS band id (e.g. exported by AOTS)
        return passband
    system = str(point.get('system') or point.get('instrument') or '')
    # ISIS "box" magnitudes are averages over spectra (e.g. IUE), not catalog
    # bands; they stay in the SED fit's observed points only.
    if system.lower() == 'box':
        return None
    return sed.astra_band_id(system, passband, str(point.get('vizier') or ''))


def _import_photometry_point(star, point: dict, band: str, *, default_source: str) -> bool:
    mag = point.get('mag')
    if mag is None:
        mag = point.get('magnitude')
    err = float(point.get('magErr') or point.get('magnitudeErr') or point.get('error') or 0)
    # Box fluxes and other non-magnitude entries carry no magnitude (0 ± 0).
    if mag is None or (point.get('type') or 'magnitude') != 'magnitude' or (not mag and not err):
        return False
    wavelength = float(point.get('l') or point.get('wl') or point.get('wavelength') or 0)
    Photometry.objects.create(
        star=star,
        band=band,
        measurement=float(mag),
        error=err,
        unit='mag',
        wavelength=wavelength or BAND_WAVELENGTHS.get(band, 0),
        source=str(point.get('system') or point.get('instrument') or default_source),
    )
    return True


def _import_photometry_points(project, star, photometry_container: dict) -> None:
    """
    The star's measured photometry: ``sedPoints`` (package v1.1, the SED
    photometry ASTRA fits) and general ``points``. Bands use AOTS ids
    (``2MASS.H``) so the star's SED plot finds their zero points; a band the
    star already has (e.g. Gaia from the catalog, or a re-import) is kept.
    """
    existing = set(star.photometry_set.values_list('band', flat=True))
    for key in ('sedPoints', 'points'):
        for point in photometry_container.get(key) or []:
            if not isinstance(point, dict):
                continue
            band = _photometry_band(point)
            if band is None or band in existing:
                continue
            if _import_photometry_point(star, point, band, default_source='ASTRA import'):
                existing.add(band)


def import_astra_package(project, raw: bytes, *, star_names: list[str] | None = None) -> tuple[InteropImportBatch, ImportResult]:
    package = read_astra_package(raw)
    batch = InteropImportBatch.objects.create(
        project=project,
        source=InteropRecord.SOURCE_ASTRA,
        filename='import.astra',
        status='running',
    )
    result = ImportResult(warnings=list(package.warnings))
    reader = package.blob_reader()

    stars_data = package.stars
    if star_names:
        allowed = {name.lower() for name in star_names}
        stars_data = [
            s for s in stars_data
            if (s.get('alias') or '').lower() in allowed or (s.get('jname') or '').lower() in allowed
        ]

    with transaction.atomic():
        for astra_star in stars_data:
            astra_id = astra_star.get('id') or str(uuid.uuid4())
            ra = float(astra_star.get('ra') or 0)
            dec = float(astra_star.get('dec') or 0)
            name = (astra_star.get('alias') or astra_star.get('jname') or f'ASTRA-{astra_id[:8]}').strip()

            star = match_star(project, astra_star)
            if star:
                result.updated_stars += 1
            else:
                star = star_io.create_star(name=name, project=project, ra=ra, dec=dec)
                result.created_stars += 1
            apply_identifiers(star, astra_star)
            _link_record(batch, InteropRecord.SOURCE_ASTRA, astra_id, star)
            # Originals let export write back what AOTS does not model (interop/originals.py).
            def keep(kind, external_id, obj, exclude=()):
                store_original(
                    project=project, kind=kind, external_id=external_id, obj=obj,
                    reader=reader, batch=batch, exclude=exclude,
                )

            keep(InteropOriginal.KIND_STAR, astra_id, astra_star, exclude=('spectra', 'rv', 'photometry'))
            if astra_star.get('photometry'):
                keep(
                    InteropOriginal.KIND_PHOTOMETRY, astra_id, astra_star['photometry'],
                    exclude=('lightcurves', 'lcFits', 'sedModels'),
                )

            spectrum_map: dict[str, Spectrum] = {}
            for spec_obj in astra_star.get('spectra') or []:
                spec_id = spec_obj.get('id') or str(uuid.uuid4())
                # Kept even when the spectrum is skipped as already imported, so a
                # re-import fills in originals for data imported before.
                keep(InteropOriginal.KIND_SPECTRUM, spec_id, spec_obj, exclude=('fits',))
                for fit in spec_obj.get('fits') or []:
                    if fit.get('id'):
                        keep(InteropOriginal.KIND_SPECTRAL_FIT, fit['id'], fit)
                coadd = spectrum.is_coadd(spec_obj)
                fits_path = spectrum.write_spectrum_fits(
                    spec_obj, reader, ra=ra, dec=dec, objectname=star.name,
                )
                with open(fits_path, 'rb') as fh:
                    specfile = SpecFile.objects.create(
                        project=project,
                        specfile=File(fh, name=f'astra_{spec_id}.fits'),
                        instrument=spectrum.spectrum_instrument(spec_obj),
                    )
                from observations.auxil import read_spectrum
                added, message = read_spectrum.process_specfile(
                    specfile.pk, create_new_star=False, add_to_existing_spectrum=not coadd,
                )
                # process_specfile deletes files it rejects (duplicate, no star).
                if not added and not SpecFile.objects.filter(pk=specfile.pk).exists():
                    fit_count = len(spec_obj.get('fits') or [])
                    result.warnings.append(
                        f'{star.name}: spectrum {spec_obj.get("file") or spec_id} skipped '
                        f'({message}); {fit_count} spectral fit(s) not imported.'
                    )
                    os.unlink(fits_path)
                    continue
                specfile.refresh_from_db()
                if specfile.spectrum_id:
                    spectrum_obj = specfile.spectrum
                    spectrum_obj.star = star
                    spectrum_obj.project = project
                    spectrum_obj.master = coadd
                    spectrum_obj.save(update_fields=['star', 'project', 'master'])
                    spectrum_map[spec_id] = spectrum_obj
                    _link_record(batch, InteropRecord.SOURCE_ASTRA, spec_id, spectrum_obj)
                    result.created_spectra += 1

                for fit in spec_obj.get('fits') or []:
                    fit_id = fit.get('id') or str(uuid.uuid4())
                    h5 = spectral_fit.build_spectral_fit_hdf5(
                        fit, reader, star_name=star.name, ra=ra, dec=dec,
                    )
                    if _create_analysis_from_path(
                        project, star, h5, AnalysisCategory.SPECTRAL_FIT,
                        batch=batch, external_id=fit_id,
                        is_best_fit=bool(fit.get('isBestFit')),
                        spectrum_obj=spectrum_map.get(spec_id),
                        warnings=result.warnings,
                    ):
                        result.created_analyses += 1
                try:
                    os.unlink(fits_path)
                except OSError:
                    pass

            photometry = astra_star.get('photometry') or {}
            if photometry:
                _import_photometry_points(project, star, photometry)

            # One AOTS light curve per (ASTRA source, filter), e.g. ATLAS o/c/H.
            lc_map: dict[tuple[str, str], LightCurve] = {}
            for source_key, lc_obj in (photometry.get('lightcurves') or {}).items():
                source = str(source_key)
                keep(InteropOriginal.KIND_LIGHTCURVE, f'{astra_id}:lc:{source}', lc_obj)
                for filter_name, indices in lightcurve.lightcurve_filter_groups(lc_obj, reader):
                    split = indices is not None
                    lc_id = f'{astra_id}:lc:{source}:{filter_name}' if split else f'{astra_id}:lc:{source}'
                    label = f'{source} {filter_name}' if split else source
                    # The label doubles as instrument so filters of one source
                    # never look like duplicates of each other.
                    lc_path = lightcurve.write_lightcurve_fits(
                        lc_obj, reader, indices=indices,
                        source=label, ra=ra, dec=dec, objectname=star.name,
                    )
                    with open(lc_path, 'rb') as fh:
                        lc = LightCurve.objects.create(
                            project=project,
                            star=star,
                            lcfile=File(fh, name=f'astra_{label.replace(" ", "_")}.fits'),
                        )
                    from observations.auxil import read_lightcurve
                    added, message = read_lightcurve.process_lightcurve(lc.pk, create_new_star=False)
                    os.unlink(lc_path)
                    if not added:
                        result.warnings.append(f'{star.name}: light curve {label} skipped ({message}).')
                        continue
                    lc.refresh_from_db()
                    # Ingestion sets passband 'UK' (generic FITS header).
                    lc.star = star
                    lc.passband = filter_name or source
                    lc.save(update_fields=['star', 'passband'])
                    lc_map[(source, filter_name)] = lc
                    _link_record(batch, InteropRecord.SOURCE_ASTRA, lc_id, lc)
                    result.created_lightcurves += 1

            for source_key, fits in (photometry.get('lcFits') or {}).items():
                source_lcs = {f: lc for (s, f), lc in lc_map.items() if s == str(source_key)}
                for fit in fits or []:
                    # ASTRA LC fits belong to a source and name their filter.
                    fit_lc = source_lcs.get(fit.get('filter') or '')
                    if fit_lc is None and len(source_lcs) == 1:
                        fit_lc = next(iter(source_lcs.values()))
                    fit_id = fit.get('id') or str(uuid.uuid4())
                    keep(InteropOriginal.KIND_LC_FIT, fit_id, fit)
                    h5 = lc_fit.build_lc_fit_hdf5(
                        fit, reader, star_name=star.name, ra=ra, dec=dec,
                    )
                    if _create_analysis_from_path(
                        project, star, h5, AnalysisCategory.LIGHTCURVE_FIT,
                        batch=batch, external_id=fit_id,
                        is_best_fit=bool(fit.get('isBestFit')),
                        lightcurve_obj=fit_lc,
                        warnings=result.warnings,
                    ):
                        result.created_analyses += 1

            for sed_model in (photometry.get('sedModels') or []):
                sed_id = sed_model.get('id') or str(uuid.uuid4())
                keep(InteropOriginal.KIND_SED_MODEL, sed_id, sed_model)
                h5 = sed.build_sed_hdf5(
                    sed_model, reader, star_name=star.name, ra=ra, dec=dec,
                    sed_points=photometry.get('sedPoints'),
                )
                if _create_analysis_from_path(
                    project, star, h5, AnalysisCategory.SED_FIT,
                    batch=batch, external_id=sed_id,
                    is_best_fit=bool(sed_model.get('isBestFit')),
                    warnings=result.warnings,
                ):
                    result.created_analyses += 1

            rv_container = astra_star.get('rv')
            if rv_container:
                rv_id = rv_container.get('id') or f'{astra_id}:rv'
                keep(InteropOriginal.KIND_RV, rv_id, _rv_original(rv_container))
                h5 = rv.build_rv_hdf5(rv_container, star_name=star.name, ra=ra, dec=dec)
                if _create_analysis_from_path(
                    project, star, h5, AnalysisCategory.RV_CURVE,
                    batch=batch, external_id=rv_id,
                    warnings=result.warnings,
                ):
                    result.created_analyses += 1

            _import_summary_parameters(project, star, astra_star)
            _import_references(star, astra_star)

    batch.status = 'completed'
    batch.summary = {
        'created_stars': result.created_stars,
        'updated_stars': result.updated_stars,
        'created_spectra': result.created_spectra,
        'created_lightcurves': result.created_lightcurves,
        'created_analyses': result.created_analyses,
    }
    batch.warnings = result.warnings
    batch.save(update_fields=['status', 'summary', 'warnings'])
    return batch, result


# ASTRA star summary -> (value key, error key, AOTS name, component, unit). The
# error key may come with "<key>Up"/"<key>Down" asymmetric bounds.
_SUMMARY_FIELDS = (
    ('rvK', 'rvEK', 'k', 1, 'km/s'),
    ('rvPeriod', 'rvEPeriod', 'p', 0, 'd'),
    ('teff', 'e_teff', 'teff', 1, 'K'),
    ('logg', 'e_logg', 'logg', 1, 'dex'),
    ('he', 'e_he', 'he', 1, 'dex'),
    # Gaia RUWE travels with ASTRA's SED models (see _summary_values).
    ('ruwe', 'ruweErr', 'ruwe', 0, ''),
    # TESS CROWDSAP: share of the TESS aperture flux that comes from the target.
    ('tessCrowdsap', 'tessCrowdsapErr', 'tess_crowdsap', 0, ''),
    ('photIncl', 'photEIncl', 'incl', 0, 'deg'),
    ('sedMass1', 'sedEMass1', 'm', 1, 'solMass'),
    ('sedRadius1', 'sedERadius1', 'rad', 1, 'solRad'),
    ('sedLum1', 'sedELum1', 'L', 1, 'solLum'),
    ('sedMass2', 'sedEMass2', 'm', 2, 'solMass'),
    ('sedRadius2', 'sedERadius2', 'rad', 2, 'solRad'),
    ('sedLum2', 'sedELum2', 'L', 2, 'solLum'),
    # Galactic kinematics (heliocentric UVW, galactocentric XYZ; see DEFAULT_PARAMETERS).
    ('galU', 'galEU', 'gal_u', 0, 'km/s'),
    ('galV', 'galEV', 'gal_v', 0, 'km/s'),
    ('galW', 'galEW', 'gal_w', 0, 'km/s'),
    ('galX', 'galEX', 'gal_x', 0, 'kpc'),
    ('galY', 'galEY', 'gal_y', 0, 'kpc'),
    ('galZ', 'galEZ', 'gal_z', 0, 'kpc'),
    ('galPThin', 'galEPThin', 'p_thin', 0, ''),
    ('galPThick', 'galEPThick', 'p_thick', 0, ''),
    ('galPHalo', 'galEPHalo', 'p_halo', 0, ''),
)
# Fields where 0 is a value, not ASTRA's "unset" (e.g. no halo membership).
_ZERO_IS_VALUE = frozenset({'p_thin', 'p_thick', 'p_halo'})


# ASTRA track-summary key (StarTrackSummary starKey) -> AOTS parameter, unit.
_TRACK_QUANTITIES = {
    'core_mass': ('m_core', 'solMass'),
    'env_mass': ('m_env', 'solMass'),
    'mass': ('m_track', 'solMass'),
    'age': ('age', 'Myr'),
    'age_max': ('age_max', 'Myr'),
    'age_he0': ('age_he0', 'Myr'),
    'he_c': ('y_c', ''),
    'eep': ('eep', ''),
}


def _import_track_summary(star, source, astra_star: dict) -> None:
    """
    The adopted evolutionary-track fit (format 1.2 ``trk``: values as
    [value, error, errorUp, errorDown]) as primary-component parameters. A
    re-import replaces them; the fits themselves (``trackFits``) stay in the
    star original and go back on export.
    """
    from analysis.models.default_values import TRACK_PARAMETERS

    Parameter.objects.filter(
        star=star, name__in=TRACK_PARAMETERS, parameter_source=source, analysis__isnull=True,
    ).delete()
    values = ((astra_star.get('trk') or {}).get('values')) or {}
    for key, (name, unit) in _TRACK_QUANTITIES.items():
        entry = list(values.get(key) or []) + [None] * 4
        value = finite_astra_value(entry[0])
        if value is None:
            continue
        err_l, err_u = err_bounds_from_astra(entry[1] or 0, entry[2], entry[3])
        parameter_io.create_measurement(
            star=star, name=name, component=1, value=value, error_l=err_l, error_u=err_u,
            unit=unit, parameter_source=source, run_after=False,
        )


def _import_summary_abundances(star, source, astra_star: dict) -> None:
    """
    The star's adopted element abundances (``abund_<el>``, ``e_abund_<el>``,
    ``abund_<el>_limit``; log n(X)/n_total) as primary-component parameters.

    ASTRA adopts them from the best spectral fit; when the package carries the
    fits' abundances, those are imported instead, so the same values do not
    count twice (and with a shrunken error) in the consensus.
    """
    from analysis.models.elements import ELEMENTS, is_switched_off

    if any(fit.get('abund') for spec in astra_star.get('spectra') or [] for fit in spec.get('fits') or []):
        return
    for element in ELEMENTS:
        value = finite_astra_value(astra_star.get(f'abund_{element.suffix}'))
        if value is None or is_switched_off(value):
            continue
        error = abs(finite_astra_value(astra_star.get(f'e_abund_{element.suffix}')) or 0.0)
        limit = int(astra_star.get(f'abund_{element.suffix}_limit') or 0)
        Parameter.objects.filter(
            star=star, name=element.parameter, component=1, parameter_source=source, analysis__isnull=True,
        ).delete()
        parameter_io.create_measurement(
            star=star, name=element.parameter, component=1, value=value, error_l=error, error_u=error,
            unit='dex', limit=limit, parameter_source=source, run_after=False,
        )


def _import_references(star, astra_star: dict) -> None:
    """ASTRA's SIMBAD bibliography (ADS bibcodes); a re-import adds new ones."""
    from stars.models import StarReference

    for bibcode in astra_star.get('bibcodes') or []:
        bibcode = str(bibcode or '').strip()
        if bibcode:
            StarReference.objects.get_or_create(star=star, bibcode=bibcode, defaults={'source': 'ASTRA'})


def astra_gaia_release(astra_star: dict) -> str:
    """The Gaia release of ASTRA's star values: "DR4" (ASTRA 0.12+), else "DR3"."""
    release = str(astra_star.get('gaiaRelease') or '').strip().upper()
    return release if release in ('DR3', 'DR4') else 'DR3'


def _import_gaia_catalog(star, astra_star: dict) -> None:
    """ASTRA's Gaia photometry and astrometry, stored like a Gaia fetch of the same release."""
    from stars.services.gaia_import import store_gaia_values

    def pair(key, err_key):
        value = finite_astra_value(astra_star.get(key))
        return None if value is None else (value, finite_astra_value(astra_star.get(err_key)) or 0.0)

    photometry = {'G': pair('gmag', 'e_gmag'), 'BP': pair('bp', 'e_bp'), 'RP': pair('rp', 'e_rp')}
    astrometry = {'parallax': pair('plx', 'e_plx'), 'pmra': pair('pmra', 'e_pmra'), 'pmdec': pair('pmdec', 'e_pmdec')}
    correlations = {name: finite_astra_value(astra_star.get(name)) for name in ('plx_pmra_corr', 'plx_pmdec_corr', 'pmra_pmdec_corr')}
    if any(photometry.values()) or any(astrometry.values()):
        store_gaia_values(
            star, release=astra_gaia_release(astra_star), photometry=photometry, correlations=correlations, **astrometry,
        )


def _summary_values(astra_star: dict) -> dict:
    """Star summary fields plus the Gaia RUWE of the (best) SED model."""
    models = (astra_star.get('photometry') or {}).get('sedModels') or []
    models = sorted(models, key=lambda m: not m.get('isBestFit'))
    ruwe = next((m['ruwe'] for m in models if finite_astra_value(m.get('ruwe')) is not None), None)
    return dict(astra_star, ruwe=ruwe) if ruwe is not None else astra_star


def _summary_keys_from_fits(astra_star: dict) -> set[str]:
    """
    Star summary fields whose value the package's fits carry themselves:
    ASTRA adopts the star's Teff/log g/He from the best spectral fit, K and P
    from the best RV fit, the inclination from the LC fit and M/R/L from the
    SED model. Those fits are imported, so the star copies are left out.
    """
    def finite(value) -> bool:
        value = finite_astra_value(value)
        return value is not None and value != 0

    keys = {
        key
        for spec in astra_star.get('spectra') or []
        for fit in spec.get('fits') or []
        for key in ('teff', 'logg', 'he')
        if finite_astra_value(fit.get(key)) is not None
    }
    rv_fits = (astra_star.get('rv') or {}).get('fits') or []
    if any(finite(fit.get('K')) for fit in rv_fits):
        keys.add('rvK')
    if any(finite(fit.get('period')) for fit in rv_fits):
        keys.add('rvPeriod')
    photometry = astra_star.get('photometry') or {}
    lc_fits = [fit for fits in (photometry.get('lcFits') or {}).values() for fit in fits or []]
    if any(finite(fit.get('incl')) for fit in lc_fits):
        keys.add('photIncl')
    for model in photometry.get('sedModels') or []:
        for comp in model.get('components') or []:
            idx = int(comp.get('idx') or 1)
            for json_key, summary_key in (('M', 'sedMass'), ('R', 'sedRadius'), ('L', 'sedLum')):
                if finite((comp.get(json_key) or {}).get('v')):
                    keys.add(f'{summary_key}{idx}')
    return keys


def _import_summary_parameters(project, star, astra_star: dict) -> None:
    source = _parameter_source(project)
    summary = _summary_values(astra_star)
    from_fits = _summary_keys_from_fits(astra_star)
    for astra_key, err_key, name, component, unit in _SUMMARY_FIELDS:
        value = finite_astra_value(summary.get(astra_key))
        # ASTRA adopts these star values from its best fits; with the fits in
        # the package they arrive through them, so the same value does not
        # count twice (with a shrunken error) in the consensus.
        if astra_key in from_fits:
            Parameter.objects.filter(
                star=star, name=name, component=component, parameter_source=source, analysis__isnull=True,
            ).delete()
            continue
        if value is None or (not value and name not in _ZERO_IS_VALUE):
            continue
        # ASTRA's He comes from the adopted spectral fit; without an error it was
        # held fixed there (e.g. -1), not measured: kept, but marked fixed.
        fixed = name == 'he' and not finite_astra_value(summary.get(err_key))
        err_l, err_u = err_bounds_from_astra(
            summary.get(err_key) or 0,
            summary.get(f'{err_key}Up'),
            summary.get(f'{err_key}Down'),
        )
        # A re-import replaces the values of the previous one instead of piling up.
        Parameter.objects.filter(
            star=star, name=name, component=component, parameter_source=source, analysis__isnull=True,
        ).delete()
        parameter_io.create_measurement(
            star=star,
            name=name,
            component=component,
            value=value,
            error_u=err_u,
            error_l=err_l,
            unit=unit,
            fixed=fixed,
            parameter_source=source,
            run_after=False,
        )
    _import_summary_abundances(star, source, astra_star)
    _import_track_summary(star, source, astra_star)
    _import_gaia_catalog(star, astra_star)

    # Also creates derived parameters these values enable (e.g. the companion
    # mass from the SED mass), which the RV curve could not get on ingestion.
    parameter_io.after_star_parameters_batch(star)
