"""
Gaia catalogue data of a star: photometry (bands GAIA<n>.G/BP/RP) and
astrometry as parameters of a "Gaia DR<n>" source, plus derived mag, BP-RP
and absolute G. Fetching uses Gaia DR4 (stars.services.gaia_archive); DR3
values (older ASTRA packages, earlier fetches) stay under their own source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from analysis.models import ParameterSource
from analysis.services import parameter_io
from stars.services import gaia_archive

# Parameter sources per release: name, note, reference.
GAIA_RELEASES = {
    'DR4': ('Gaia DR4', '4th Gaia data release (ESA Gaia archive, gaiadr4.gaia_source)', 'https://gea.esac.esa.int/archive/'),
    'DR3': ('Gaia DR3', '3rd Gaia data release', 'https://doi.org/10.1051/0004-6361/202243940'),
}
DEFAULT_RELEASE = gaia_archive.RELEASE
GAIA_BANDS = ('G', 'BP', 'RP')

# Cone radius when the star has no Gaia id yet (DR4 positions are for J2017.5).
CONE_RADIUS_ARCSEC = 2.0

ASTROMETRY_PARAMETERS = ('parallax', 'pmra', 'pmdec')
DERIVED_PARAMETERS = ('mag', 'bp_rp', 'absolute_g_mag')
CORRELATION_PARAMETERS = ('plx_pmra_corr', 'plx_pmdec_corr', 'pmra_pmdec_corr')
ALL_GAIA_PARAMETER_NAMES = ASTROMETRY_PARAMETERS + DERIVED_PARAMETERS + ('ruwe',) + CORRELATION_PARAMETERS

_DESIGNATION_RE = re.compile(r'^\s*Gaia\s+(E?DR\d)\s+(\d+)\s*$', re.IGNORECASE)

PARALLAX_MAX_ERROR_MAS = 0.1


@dataclass
class GaiaImportResult:
    status: str  # ok | no_match | partial | error
    message: str = ''
    fields_updated: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _is_valid_value(value: Any) -> bool:
    if value is None:
        return False
    if str(value) == '--':
        return False
    try:
        return not np.isnan(float(value))
    except (TypeError, ValueError):
        return False


def _float_value(value: Any) -> float:
    return float(value)


def derive_bp_rp(bpmag: float, bpmag_err: float, rpmag: float, rpmag_err: float) -> tuple[float, float]:
    """BP-RP colour and propagated uncertainty."""
    value = bpmag - rpmag
    error = float(np.sqrt(bpmag_err ** 2 + rpmag_err ** 2))
    return value, error


def derive_absolute_g_mag(
    gmag: float,
    gmag_err: float,
    parallax_mas: float,
    parallax_err_mas: float,
) -> tuple[float, float] | None:
    """
    Absolute G-band magnitude from apparent G and parallax (mas).

    Returns None when parallax is unusable (non-positive or error > 0.1 mas).
    """
    if parallax_mas <= 0:
        return None
    if parallax_err_mas > PARALLAX_MAX_ERROR_MAS:
        return None
    value = gmag + 5.0 * np.log10(parallax_mas) - 10.0
    rel_err = parallax_err_mas / parallax_mas
    error = float(np.sqrt(gmag_err ** 2 + rel_err ** 2))
    return value, error


def derive_catalog_parameters(
    *,
    gmag: float | None,
    gmag_err: float | None,
    bpmag: float | None,
    bpmag_err: float | None,
    rpmag: float | None,
    rpmag_err: float | None,
    parallax_mas: float | None,
    parallax_err_mas: float | None,
) -> dict[str, tuple[float, float, str]]:
    """Build mag / bp_rp / absolute_g_mag parameter tuples (value, error, unit)."""
    derived: dict[str, tuple[float, float, str]] = {}

    if gmag is not None and gmag_err is not None:
        derived['mag'] = (gmag, gmag_err, 'mag')

    if (
        bpmag is not None and bpmag_err is not None
        and rpmag is not None and rpmag_err is not None
    ):
        bp_rp, bp_rp_err = derive_bp_rp(bpmag, bpmag_err, rpmag, rpmag_err)
        derived['bp_rp'] = (bp_rp, bp_rp_err, 'mag')

    if (
        gmag is not None and gmag_err is not None
        and parallax_mas is not None and parallax_err_mas is not None
    ):
        abs_mag = derive_absolute_g_mag(gmag, gmag_err, parallax_mas, parallax_err_mas)
        if abs_mag is not None:
            derived['absolute_g_mag'] = (abs_mag[0], abs_mag[1], 'mag')

    return derived


def gaia_band(release: str, band: str) -> str:
    """AOTS photometry band of a Gaia release: ("DR4", "BP") -> "GAIA4.BP"."""
    return f'GAIA{release.upper().removeprefix("DR")}.{band}'


def gaia_source_name(release: str) -> str:
    return GAIA_RELEASES.get(release.upper(), (f'Gaia {release.upper()}', '', ''))[0]


def get_or_create_gaia_source(project, release: str = DEFAULT_RELEASE) -> ParameterSource:
    name, note, reference = GAIA_RELEASES.get(release.upper(), (gaia_source_name(release), '', ''))
    source, _created = ParameterSource.objects.get_or_create(
        project=project, name=name, defaults={'note': note, 'reference': reference},
    )
    return source


def _replace_photometry_band(star, band: str, measurement: float, error: float) -> None:
    star.photometry_set.filter(band=band).delete()
    star.photometry_set.create(
        band=band,
        measurement=measurement,
        error=error,
        unit='mag',
    )


def _delete_gaia_measurements(star, source: ParameterSource, names) -> None:
    for param in star.parameter_set.filter(
        parameter_source=source,
        name__in=list(names),
        average=False,
    ):
        parameter_io.delete_measurement(param, run_after=False)


def _store_parameter(
    star,
    source: ParameterSource,
    name: str,
    value: float,
    error: float,
    unit: str,
) -> None:
    parameter_io.create_measurement(
        star=star,
        parameter_source=source,
        name=name,
        component=0,
        value=value,
        error_l=error,
        error_u=error,
        unit=unit,
        run_after=False,
    )


def store_gaia_values(
    star,
    *,
    release: str = DEFAULT_RELEASE,
    photometry: dict[str, tuple[float, float] | None],
    parallax: tuple[float, float] | None = None,
    pmra: tuple[float, float] | None = None,
    pmdec: tuple[float, float] | None = None,
    ruwe: float | None = None,
    correlations: dict[str, float | None] | None = None,
    replace_existing: bool = True,
) -> tuple[list[str], list[str]]:
    """
    Store Gaia photometry ({"G" | "BP" | "RP": (mag, err)}) and astrometry
    ((value, err) in mas, mas/yr) of one release as photometry bands
    (GAIA<n>.*) and "Gaia DR<n>" catalog parameters, plus the derived mag,
    BP-RP and absolute G. Used for archive fetches and ASTRA imports.

    Returns (fields_updated, warnings).
    """
    source = get_or_create_gaia_source(star.project, release)
    fields_updated: list[str] = []
    warnings: list[str] = []
    if replace_existing:
        _delete_gaia_measurements(star, source, ALL_GAIA_PARAMETER_NAMES)

    for band_name, measurement in photometry.items():
        if measurement is None:
            continue
        band = gaia_band(release, band_name)
        _replace_photometry_band(star, band, measurement[0], measurement[1])
        fields_updated.append(f'photometry:{band}')

    for name, measurement in (('parallax', parallax), ('pmra', pmra), ('pmdec', pmdec)):
        if measurement is not None:
            _store_parameter(star, source, name, measurement[0], measurement[1], 'mas')
            fields_updated.append(name)
    if ruwe is not None:
        _store_parameter(star, source, 'ruwe', ruwe, 0.0, '')
        fields_updated.append('ruwe')
    for name, value in (correlations or {}).items():
        if name in CORRELATION_PARAMETERS and value is not None:
            _store_parameter(star, source, name, value, 0.0, '')
            fields_updated.append(name)

    def band(name):
        return photometry.get(name) or (None, None)

    derived = derive_catalog_parameters(
        gmag=band('G')[0],
        gmag_err=band('G')[1],
        bpmag=band('BP')[0],
        bpmag_err=band('BP')[1],
        rpmag=band('RP')[0],
        rpmag_err=band('RP')[1],
        parallax_mas=parallax[0] if parallax else None,
        parallax_err_mas=parallax[1] if parallax else None,
    )
    for name, (value, error, unit) in derived.items():
        _store_parameter(star, source, name, value, error, unit)
        fields_updated.append(name)
    if photometry.get('G') and parallax and 'absolute_g_mag' not in derived:
        warnings.append(
            'absolute_g_mag not stored (parallax non-positive or parallax error > 0.1 mas).',
        )
    if fields_updated:
        parameter_io.after_star_parameters_batch(star)
    return fields_updated, warnings


def star_gaia_ids(star) -> dict[str, str]:
    """
    The star's Gaia ids from its identifiers: {"DR4": …, "DR3": …}; a bare
    number (written by older ASTRA imports) counts as an id of unknown release.
    """
    ids: dict[str, str] = {}
    for name in star.identifier_set.values_list('name', flat=True):
        match = _DESIGNATION_RE.match(name or '')
        if match:
            release = 'DR3' if match.group(1).upper() == 'EDR3' else match.group(1).upper()
            ids.setdefault(release, match.group(2))
        elif (name or '').strip().isdigit() and len(name.strip()) >= 15:
            ids.setdefault('unknown', name.strip())
    return ids


def set_gaia_identifiers(star, *, dr4: str = '', dr3: str = '') -> None:
    """"Gaia DR4 <id>" / "Gaia DR3 <id>" aliases; a bare-number alias of the same id is replaced."""
    from stars.models import Identifier

    for release, number in (('DR4', dr4), ('DR3', dr3)):
        if not number:
            continue
        star.identifier_set.filter(name=number).delete()
        name = f'Gaia {release} {number}'
        href = ''
        if release == 'DR3':   # SIMBAD names stars by their DR3 id
            href = f'https://simbad.cds.unistra.fr/simbad/sim-id?Ident=Gaia+DR3+{number}'
        Identifier.objects.get_or_create(
            project=star.project, star=star, name=name, defaults={'href': href},
        )


def _pair(value, error):
    if value is None:
        return None
    return value, error if error is not None else 0.0


def _astrometry(value, error):
    if value is None or error is None:
        return None
    return value, error


def import_gaia_for_star(
    star, *, replace_existing: bool = True, query=None,
) -> GaiaImportResult:
    """
    Fetch the star's Gaia DR4 data from the ESA archive and store it.

    The star's Gaia id is used when it has one (a DR3 id is mapped to DR4
    through dr3_neighbourhood); otherwise the nearest source within
    CONE_RADIUS_ARCSEC. Adds "Gaia DR4" / "Gaia DR3" aliases.
    """
    label = gaia_archive.LABEL
    query = query or gaia_archive.run_query
    ids = star_gaia_ids(star)
    try:
        record = None
        known = ids.get('DR4') or ids.get('DR3') or ids.get('unknown')
        if known:
            dr4, dr3 = gaia_archive.resolve_ids([known], query=query)[known]
            if ids.get('DR4'):
                dr4, dr3 = ids['DR4'], dr3 or ids.get('DR3', '')
            record = gaia_archive.fetch_records([dr4], query=query).get(dr4)
            if record is not None:
                record.dr3_source_id = dr3
        if record is None:
            if star.ra is None or star.dec is None:
                return GaiaImportResult(status='error', message='Star has no coordinates (RA/Dec required).')
            matches = gaia_archive.cone_search(star.ra, star.dec, CONE_RADIUS_ARCSEC, query=query)
            if not matches:
                return GaiaImportResult(
                    status='no_match', message=f'No {label} source within {CONE_RADIUS_ARCSEC:g} arcsec.',
                )
            record = matches[0]
            record.dr3_source_id = gaia_archive.resolve_ids([record.source_id], query=query)[record.source_id][1]
    except gaia_archive.GaiaArchiveError as exc:
        return GaiaImportResult(status='error', message=str(exc))

    fields_updated, warnings = store_gaia_values(
        star,
        release=gaia_archive.RELEASE,
        photometry={
            'G': _pair(record.gmag, record.gmag_error),
            'BP': _pair(record.bpmag, record.bpmag_error),
            'RP': _pair(record.rpmag, record.rpmag_error),
        },
        parallax=_astrometry(record.parallax, record.parallax_error),
        pmra=_astrometry(record.pmra, record.pmra_error),
        pmdec=_astrometry(record.pmdec, record.pmdec_error),
        ruwe=record.ruwe,
        correlations={
            'plx_pmra_corr': record.parallax_pmra_corr,
            'plx_pmdec_corr': record.parallax_pmdec_corr,
            'pmra_pmdec_corr': record.pmra_pmdec_corr,
        },
        replace_existing=replace_existing,
    )
    set_gaia_identifiers(star, dr4=record.source_id, dr3=record.dr3_source_id)

    if not fields_updated:
        return GaiaImportResult(
            status='partial', message=f'{label} match found but no usable fields.', warnings=warnings,
        )
    return GaiaImportResult(
        status='ok' if not warnings else 'partial',
        message=f'{label} data updated ({len(fields_updated)} fields, source {record.source_id}).',
        fields_updated=fields_updated,
        warnings=warnings,
    )
