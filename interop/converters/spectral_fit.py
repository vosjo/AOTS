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

# Fit context drawn with the model (ASTRA SpectraPanel, "Flux" mode): the
# continuum, the telluric transmission riding on it, and the pixel mask
# (datatype "mask", 1 = used in the fit, 0 = ignored).
CONTINUUM_MODEL_NAME = 'continuum'
TELLURIC_MODEL_NAME = 'telluric'
FIT_MASK_MODEL_NAME = 'fit_mask'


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
    parameters.update(_abundance_parameters(fit, two_comp))
    return parameters


def _abundance_parameters(fit: dict, two_comp: bool) -> dict[str, tuple]:
    """
    Element abundances ``abund.c1``/``c2`` ({"FE": {"v", "e", "b", "f"}}) as
    ``ab_<el>`` parameters (log n(X)/n_total). ``b`` is the grid limit the value
    is pinned at (-1: lines not detected, an upper limit; +1 a lower limit),
    ``f`` frozen (held fixed). Switched-off (>= 10) and unknown elements are left out.
    """
    from analysis.auxil.parameter_flags import flags_value
    from analysis.models.elements import element_for_symbol, is_switched_off

    abund = fit.get('abund') or {}
    parameters: dict[str, tuple] = {}
    for key, component in (('c1', 1), ('c2', 2)):
        for symbol, entry in (abund.get(key) or {}).items():
            element = element_for_symbol(symbol)
            value = finite_astra_value((entry or {}).get('v'))
            if element is None or value is None or is_switched_off(value):
                continue
            error = abs(finite_astra_value(entry.get('e')) or 0.0)
            limit = int(entry.get('b') or 0)
            fixed = bool(entry.get('f')) or (not error and not limit)
            name = f'{element.parameter}{component}' if two_comp or component == 2 else element.parameter
            parameters[name] = (value, error, error, 'dex', flags_value(fixed, limit))
    return parameters


def _fit_context_models(fit: dict, reader: BlobReader, model_wl: np.ndarray) -> dict:
    n = len(model_wl)
    if not n:
        return {}
    model: dict = {}
    continuum = np.asarray(reader.get_doubles(fit.get('b_splines', -1)), dtype=float)
    has_continuum = len(continuum) == n
    if has_continuum:
        model[CONTINUUM_MODEL_NAME] = {
            'data': (model_wl, continuum, None), 'datatype': 'continuous', 'label': 'Continuum',
        }
    telluric = np.asarray(reader.get_doubles(fit.get('b_telluric', -1)), dtype=float)
    if len(telluric) == n:
        # A factor in [0, 1]; on the continuum it reads as absorption next to the model.
        scale = np.where(continuum != 0, continuum, 1.0) if has_continuum else 1.0
        model[TELLURIC_MODEL_NAME] = {
            'data': (model_wl, telluric * scale, None), 'datatype': 'continuous',
            'label': 'Telluric transmission',
        }
    used = np.frombuffer(reader.get_bytes(fit.get('b_ignore', -1)), dtype=np.uint8)
    if len(used) == n and not used.all():
        model[FIT_MASK_MODEL_NAME] = {
            'data': (model_wl, (used > 0).astype(float), None), 'datatype': 'mask',
            'label': 'Ignored in fit',
        }
    return model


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


def spectral_fit_label(fit: dict) -> str:
    """
    What tells ASTRA's fits of one spectrum apart in the fit selector:
    backend, components, chi-squared, date, "best" and ASTRA's bad flag,
    e.g. "GAEL · 2 comp. · χ² 244 079 · 2026-09-03 · best · flagged as bad".
    """
    if fit.get('label'):
        return str(fit['label'])
    model_id = str(fit.get('modelId') or fit.get('method') or '').strip()
    parts = [model_id.split(' · ')[0] if model_id else 'Spectral fit']
    parts.append(f'{spectral_fit_component_count(fit)} comp.')
    chi2 = finite_astra_value(fit.get('chi2'))
    if chi2:
        parts.append(f'χ² {chi2:,.0f}'.replace(',', ' ') if chi2 >= 1000 else f'χ² {chi2:.3g}')
    created = str(fit.get('created') or '')[:10]
    if created:
        parts.append(created)
    if fit.get('isBestFit'):
        parts.append('best')
    # ASTRA's isFlagged: "Flagged as bad" (its RV points are excluded too).
    if fit.get('isFlagged'):
        parts.append('flagged as bad')
    return ' · '.join(parts)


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
        model.update(_fit_context_models(fit, reader, model_wl))

    parameters = _spectral_parameters(fit)

    fit_id = fit.get('id') or str(uuid.uuid4())
    fits = [{
        'id': fit_id,
        'label': spectral_fit_label(fit),
        'is_best_fit': bool(fit.get('isBestFit')),
        # The model grid(s), e.g. "GAEL · synthe/processed + synthe/processed".
        'method': fit.get('method') or fit.get('modelId') or '',
        'created': fit.get('created') or '',
        'flagged': bool(fit.get('isFlagged')),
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
