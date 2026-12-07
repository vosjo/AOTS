"""ASTRA SED model → AOTS SED HDF5 layout."""

from __future__ import annotations

import os
import tempfile

import h5py
import numpy as np

from analysis.auxil.sed_hdf5 import apply_isis_model_attrs, apply_sed_axis_attrs
from interop.astra_errors import read_astra_param_errors
from interop.blob_pool import BlobReader


def _write_ci_scalar(ci_grp, key: str, value: float, err_l: float, err_u: float) -> None:
    value = float(value)
    err_l = float(err_l)
    err_u = float(err_u)
    ci_grp.create_dataset(key, data=value)
    ci_grp.create_dataset(f'{key}_l', data=value - err_l)
    ci_grp.create_dataset(f'{key}_u', data=value + err_u)


def _read_asym(obj: dict) -> tuple[float, float, float]:
    if not isinstance(obj, dict):
        return 0.0, 0.0, 0.0
    value = float(obj.get('v', 0) or 0)
    err_u = float(obj.get('u', 0) or 0)
    err_l = float(obj.get('d', 0) or 0)
    return value, err_l, err_u


# ASTRA SEDParamStatus: 0 fitted, 1 prescribed (e.g. from spectroscopy), 2 fixed.
# Neither of the latter is a result of the SED fit.
SED_STATUS_NOT_FITTED = (1, 2)
# CI group attribute listing the CI keys that were not fitted.
CI_FIXED_ATTR = 'fixed_params'


def _mark_ci_fixed(ci_grp, key: str) -> None:
    keys = [k.decode() if isinstance(k, bytes) else str(k) for k in ci_grp.attrs.get(CI_FIXED_ATTR, [])]
    if key not in keys:
        ci_grp.attrs[CI_FIXED_ATTR] = keys + [key]


def _write_component_ci(ci_grp, component: dict) -> None:
    idx = int(component.get('idx', 1) or 1)

    def ci_key(base: str) -> str:
        return base if idx == 1 else f'{base}{idx}'

    scalar_map = (
        ('teff', 'teff', 'teff_eu', 'teff_ed'),
        ('logg', 'logg', 'logg_eu', 'logg_ed'),
        ('z', 'z', None, None),
        ('vmicro', 'xi', None, None),
        ('he', 'he', 'he_eu', 'he_ed'),
        ('sr', 'sr', 'sr_eu', 'sr_ed'),
    )
    for ci_base, src_val, src_up, src_down in scalar_map:
        value = float(component.get(src_val, 0) or 0)
        if src_up and src_down:
            err_u = float(component.get(src_up, 0) or 0)
            err_l = float(component.get(src_down, 0) or 0)
        else:
            err_l = err_u = 0.0
        if not (value or err_l or err_u):
            continue
        key = ci_key(ci_base)
        _write_ci_scalar(ci_grp, key, value, err_l, err_u)
        if component.get(f'{src_val}_st') in SED_STATUS_NOT_FITTED:
            _mark_ci_fixed(ci_grp, key)

    for ci_base, json_key, med_json_key in (
        ('rad', 'R', 'R_med'),
        ('m', 'M', 'M_med'),
        ('L', 'L', 'L_med'),
    ):
        value, err_l, err_u = _read_asym(component.get(json_key) or {})
        if value or err_l or err_u:
            _write_ci_scalar(ci_grp, ci_key(ci_base), value, err_l, err_u)
        med_value, med_l, med_u = _read_asym(component.get(med_json_key) or {})
        if med_value or med_l or med_u:
            _write_ci_scalar(ci_grp, f'{ci_key(ci_base)}_med', med_value, med_l, med_u)


# ASTRA/ISIS photometric system -> AOTS survey prefix (stars.photometry_bands).
_ASTRA_SYSTEMS = {
    '2MASS': '2MASS', 'GAIA': 'GAIA3', 'PS1': 'PANSTAR', 'PANSTARRS': 'PANSTAR', 'SDSS': 'SDSS',
    'GALEX': 'GALEX', 'WISE': 'WISE', 'APASS': 'APASS', 'SKYMAPPER': 'SKYMAP', 'JOHNSON': 'JOHNSON',
}
_ASTRA_PASSBANDS = {'GBP': 'BP', 'GRP': 'RP', 'KS': 'K'}


def astra_band_id(system: str, passband: str, vizier: str = '') -> str:
    """
    AOTS band id ("2MASS.H", "GAIA3.BP", ...) of an ASTRA SED photometry point.
    Systems AOTS does not know keep their own name ("HIPPARCOS.HP"); the star's
    SED plot leaves out bands without a zero point.
    """
    system_key = (system or '').strip().upper()
    band = (passband or '').strip().upper()
    survey = _ASTRA_SYSTEMS.get(system_key, system_key)
    if survey == 'GAIA3':
        catalog = (vizier or '').lower()
        if catalog.startswith('i/345'):
            survey = 'GAIA2'
        elif 'dr4' in catalog:   # gaiadr4.gaia_source (ESA archive)
            survey = 'GAIA4'
    band = _ASTRA_PASSBANDS.get(band, band)
    return f'{survey}.{band}' if survey else band


# DATA datasets of the observed photometry (generic AOTS SED layout, read back
# by interop.sed_export._observed_from_data).
OBSERVED_DATASET = 'Obs'
OBSERVED_FLAGGED_DATASET = 'Obs_flagged'


def _observed_rows(points: list[dict]) -> list[tuple[float, float, float, str]]:
    """(wavelength Å, flux erg/s/cm²/Å, flux error, band) of measured SED points."""
    rows = []
    for point in points:
        if not isinstance(point, dict):
            continue
        wl = float(point.get('l') or 0)
        flux = float(point.get('f') or 0)
        if wl <= 0 or flux <= 0:
            continue
        fmin, fmax = float(point.get('fmin') or 0), float(point.get('fmax') or 0)
        err = (fmax - fmin) / 2 if fmax > fmin > 0 else 0.0
        band = f"{point.get('system') or ''} {point.get('passband') or ''}".strip()
        rows.append((wl, flux, err, band))
    return rows


def _write_observed(hdf, points: list[dict]) -> None:
    """
    Measured photometry as discrete DATA series, so the SED plot shows it.

    ISIS photometry flags other than 0 (ASTRA passes them on unchanged; e.g. 8
    for photometry of a close neighbour) go to a separate series.
    """
    groups = {
        OBSERVED_DATASET: [p for p in points if isinstance(p, dict) and not p.get('flag')],
        OBSERVED_FLAGGED_DATASET: [p for p in points if isinstance(p, dict) and p.get('flag')],
    }
    labels = {OBSERVED_DATASET: 'Observed', OBSERVED_FLAGGED_DATASET: 'Observed (flagged)'}
    dtype = np.dtype([('wave', 'f8'), ('flux', 'f8'), ('flux_err', 'f8'), ('photband', 'S40')])
    data_grp = None
    for name, group_points in groups.items():
        rows = _observed_rows(group_points)
        if not rows:
            continue
        if data_grp is None:
            data_grp = hdf.create_group('DATA')
            apply_sed_axis_attrs(data_grp)
        table = np.array(
            [(wl, flux, err, band.encode('utf-8')[:40]) for wl, flux, err, band in rows], dtype=dtype,
        )
        ds = data_grp.create_dataset(name, data=table)
        ds.attrs['datatype'] = 'discrete'
        ds.attrs['xpar'] = 'wave'
        ds.attrs['ypar'] = 'flux'
        ds.attrs['label'] = labels[name]
        if name == OBSERVED_FLAGGED_DATASET:
            ds.attrs['flagged'] = True


def build_sed_hdf5(
    sed_model: dict,
    reader: BlobReader,
    *,
    star_name: str,
    ra: float,
    dec: float,
    output_path: str | None = None,
    sed_points: list[dict] | None = None,
) -> str:
    """
    ``sed_points`` is the star's measured SED photometry (package v1.1
    ``photometry.sedPoints``), used when the model has no ``observed`` points.
    """
    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)

    model_wl = np.asarray(reader.get_doubles(sed_model.get('b_modelWl', -1)), dtype=float)
    model_flux = np.asarray(reader.get_doubles(sed_model.get('b_modelFlux', -1)), dtype=float)

    with h5py.File(output_path, 'w') as hdf:
        hdf.attrs['type'] = 'SF'
        info = hdf.create_group('info')
        info.create_dataset('oname', data=star_name)
        info.create_dataset('jradeg', data=float(ra))
        info.create_dataset('jdedeg', data=float(dec))

        results = hdf.create_group('results')
        imin = results.create_group('iminimize')
        ci = imin.create_group('CI')

        global_map = (
            ('ebvSF', 'ebv', 'ebvSFErr'),
            ('ebvSFD', 'ebv_sfd', 'ebvSFDErr'),
            ('chi2r', 'chi2r', None),
            ('logTheta', 'logtheta', 'logThetaErr'),
            ('plx', 'plx', 'plxErr'),
            ('distMode', 'd', 'distModeErr'),
            ('distMed', 'dist_med', 'distMedErr'),
        )
        for src, ci_key, err_key in global_map:
            if src not in sed_model:
                continue
            value = float(sed_model.get(src, 0) or 0)
            if err_key:
                _, err_l, err_u = read_astra_param_errors(sed_model, err_key)
            else:
                err_l = err_u = 0.0
            if value or err_l or err_u:
                _write_ci_scalar(ci, ci_key, value, err_l, err_u)

        for comp in sed_model.get('components') or []:
            if isinstance(comp, dict):
                _write_component_ci(ci, comp)

        # Legacy single-component top-level fields (no components array).
        if not sed_model.get('components'):
            for val_key, ci_base, err_key in (
                ('teff', 'teff', 'teffErr'),
                ('logg', 'logg', 'loggErr'),
            ):
                if val_key not in sed_model:
                    continue
                value = float(sed_model.get(val_key, 0) or 0)
                _, err_l, err_u = read_astra_param_errors(sed_model, err_key)
                if value or err_l or err_u:
                    _write_ci_scalar(ci, f'{ci_base}1', value, err_l, err_u)

            if 'ebvSF' in sed_model and 'ebv' not in ci:
                value = float(sed_model.get('ebvSF', 0) or 0)
                _, err_l, err_u = read_astra_param_errors(sed_model, 'ebvSFErr')
                _write_ci_scalar(ci, 'ebv', value, err_l, err_u)

        _write_observed(hdf, sed_model.get('observed') or sed_points or [])

        if len(model_wl) and len(model_flux):
            master = hdf.create_group('master')
            apply_sed_axis_attrs(master)
            dtype = np.dtype([('wavelength', 'f8'), ('flux', 'f8')])
            n = min(len(model_wl), len(model_flux))
            master.create_dataset(
                'sed',
                data=np.array(list(zip(model_wl[:n], model_flux[:n])), dtype=dtype),
            )
            apply_isis_model_attrs(master)

    return output_path
