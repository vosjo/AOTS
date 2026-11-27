"""ASTRA spectral fit → AOTS multi-fit HDF5 v2."""

from __future__ import annotations

import os
import tempfile
import uuid

import numpy as np

from analysis.auxil.multi_fit_hdf5 import write_multi_fit_v2
from analysis.auxil.sed_hdf5 import apply_sed_axis_attrs
from interop.astra_errors import finite_astra_value, read_astra_param_errors
from interop.blob_pool import BlobReader

# AOTS parameter base -> (ASTRA value key, ASTRA error key, unit). For the
# second component of a two-component fit ASTRA appends "2" to both keys.
SPECTRAL_PARAM_MAP = {
    'teff': ('teff', 'teffErr', 'K'),
    'logg': ('logg', 'loggErr', 'dex'),
    'he': ('he', 'heErr', 'dex'),   # log(n_He/n_H)
    'vsini': ('vsini', 'vsiniErr', 'km/s'),
    'rv': ('rv', 'rvErr', 'km/s'),
    'metal': ('metal', 'metalErr', 'dex'),
    'macro': ('macro', 'macroErr', 'km/s'),
    'micro': ('micro', 'microErr', 'km/s'),
}

# Surface ratio of the two components (two-component fits only).
SURFACE_RATIO_PARAM = 'surface_ratio'

# MODEL dataset names for two-component fits. The light fraction is stored as
# "auxiliary" so plots skip it but it survives container merges and export.
COMPONENT_MODEL_NAMES = ('component_1', 'component_2')
LIGHT_FRACTION_MODEL_NAME = 'light_fraction_1'


def _astra_param(fit: dict, value_key: str, err_key: str, unit: str):
    value = finite_astra_value(fit.get(value_key))
    if value is None:
        return None
    _, err_l, err_u = read_astra_param_errors(fit, err_key)
    # ASTRA gives parameters held fixed in the fit (e.g. v_micro 0, He -1) no
    # error. They are kept, marked fixed: no measurement, but part of the fit.
    fixed = not err_l and not err_u
    return value, err_l, err_u, unit, fixed


def spectral_fit_component_count(fit: dict) -> int:
    try:
        return 2 if int(fit.get('nComp') or 1) >= 2 else 1
    except (TypeError, ValueError):
        return 1


def _spectral_parameters(fit: dict) -> dict[str, tuple]:
    two_comp = spectral_fit_component_count(fit) == 2
    parameters: dict[str, tuple] = {}
    for pname, (vkey, ekey, unit) in SPECTRAL_PARAM_MAP.items():
        record = _astra_param(fit, vkey, ekey, unit)
        if record is not None:
            parameters[f'{pname}1' if two_comp else pname] = record
        if two_comp:
            record = _astra_param(fit, f'{vkey}2', f'{vkey}2Err', unit)
            if record is not None:
                parameters[f'{pname}2'] = record
    if two_comp:
        record = _astra_param(fit, 'surRatio', 'surRatioErr', '')
        if record is not None:
            parameters[SURFACE_RATIO_PARAM] = record
    return parameters


def _component_models(fit: dict, reader: BlobReader, model_wl: np.ndarray) -> dict:
    model: dict = {}
    if spectral_fit_component_count(fit) != 2 or not len(model_wl):
        return model
    series = (
        (COMPONENT_MODEL_NAMES[0], 'b_modelC1', 'continuous', 'Component 1'),
        (COMPONENT_MODEL_NAMES[1], 'b_modelC2', 'continuous', 'Component 2'),
        (LIGHT_FRACTION_MODEL_NAME, 'b_lightC1', 'auxiliary', 'Light fraction (component 1)'),
    )
    for name, blob_key, datatype, label in series:
        values = np.asarray(reader.get_doubles(fit.get(blob_key, -1)), dtype=float)
        n = min(len(values), len(model_wl))
        if n:
            model[name] = {
                'data': (model_wl[:n], values[:n], None),
                'datatype': datatype,
                'label': label,
            }
    return model


def build_spectral_fit_hdf5(
    fit: dict,
    reader: BlobReader,
    *,
    star_name: str,
    ra: float,
    dec: float,
    output_path: str | None = None,
    uploaded_by_user_id: int | None = None,
    uploaded_by_username: str = '',
) -> str:
    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)

    model_wl = np.asarray(reader.get_doubles(fit.get('b_modelWl', -1)), dtype=float)
    model_flux = np.asarray(reader.get_doubles(fit.get('b_modelFlux', -1)), dtype=float)
    rebinned = np.asarray(reader.get_doubles(fit.get('b_rebinFlux', -1)), dtype=float)
    rebinned_err = np.asarray(reader.get_doubles(fit.get('b_rebinSig', -1)), dtype=float)

    measurements_data = None
    data_attrs = {'xlabel': 'wavelength', 'ylabel': 'flux', 'xscale': 'linear', 'yscale': 'linear'}
    if len(rebinned):
        n = min(len(rebinned), len(model_wl) if len(model_wl) else len(rebinned))
        wl = model_wl[:n] if len(model_wl) >= n else np.arange(n, dtype=float)
        err = rebinned_err[:n] if len(rebinned_err) >= n else np.zeros(n)
        dtype = np.dtype([('wavelength', 'f8'), ('flux', 'f8'), ('flux_err', 'f8')])
        arr = np.array(list(zip(wl, rebinned[:n], err)), dtype=dtype)
        measurements_data = {
            'observed': {
                'data': arr,
                'attrs': {
                    'datatype': 'continuous',
                    'xpar': 'wavelength',
                    'ypar': 'flux',
                },
            },
        }

    model = {}
    if len(model_wl) and len(model_flux):
        model['model'] = (model_wl, model_flux, None)
        model.update(_component_models(fit, reader, model_wl))

    parameters = _spectral_parameters(fit)

    fit_id = fit.get('id') or str(uuid.uuid4())
    fits = [{
        'id': fit_id,
        'label': fit.get('label') or fit.get('method') or f'Spectral fit — {star_name}',
        'is_best_fit': bool(fit.get('isBestFit')),
        'method': fit.get('method') or '',
        'external_id': fit_id,
        'parameters': parameters,
        'model': model,
        'model_xlabel': 'wavelength',
        'model_ylabel': 'flux',
        'uploaded_by_user_id': uploaded_by_user_id,
        'uploaded_by_username': uploaded_by_username,
    }]

    write_multi_fit_v2(
        output_path,
        category='spectral_fit',
        hdf5_type='XF',
        measurements_data=measurements_data,
        data_group_attrs=data_attrs if measurements_data else None,
        fits=fits,
        systemname=star_name,
        ra=ra,
        dec=dec,
        name=f'Spectral fit — {star_name}',
    )
    return output_path
