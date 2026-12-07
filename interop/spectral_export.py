"""Map AOTS spectral fit HDF5 data to ASTRA .astra spectral fit JSON."""

from __future__ import annotations

from typing import Any

from analysis.auxil.multi_fit_hdf5 import get_fit_parameters_dict, is_multi_fit_v2, list_fits
from interop.astra_errors import errors_from_aots_raw, symmetric_error, write_astra_param
from interop.blob_pool import BlobPool
from interop.converters.spectral_fit import (
    COMPONENT_MODEL_NAMES,
    LIGHT_FRACTION_MODEL_NAME,
    SPECTRAL_PARAM_MAP,
    SURFACE_RATIO_PARAM,
)

# Names AOTS may store a spectral parameter under. ASTRA's "metal" is [M/H]
# (SYNTHE); AOTS "z" is [Fe/H] and is no longer written back as "metal".
_AOTS_PARAM_NAMES = {
    'metal': ('metal', 'mh'),
    'vsini': ('vsini', 'vrot'),
    'micro': ('micro', 'vmicro'),
    'macro': ('macro', 'vmacro'),
}

# MODEL dataset -> ASTRA flux blob key; all share the wavelength grid of "model".
_COMPONENT_BLOBS = {
    COMPONENT_MODEL_NAMES[0]: 'b_modelC1',
    COMPONENT_MODEL_NAMES[1]: 'b_modelC2',
    LIGHT_FRACTION_MODEL_NAME: 'b_lightC1',
}


def _lookup(params: dict, base: str, suffix: str) -> tuple[float, float, float] | None:
    for name in _AOTS_PARAM_NAMES.get(base, (base,)):
        if f'{name}{suffix}' in params:
            return errors_from_aots_raw(params[f'{name}{suffix}'])
    return None


def _is_two_component(params: dict) -> bool:
    return any(_lookup(params, base, '2') is not None for base in SPECTRAL_PARAM_MAP)


def _write_symmetric(entry: dict, value_key: str, err_key: str, record) -> None:
    # ASTRA keeps only a symmetric error for the second component.
    value, err_l, err_u = record
    entry[value_key] = float(value)
    err = symmetric_error(err_l, err_u)
    if err > 0:
        entry[err_key] = err


def _apply_parameters(entry: dict, params: dict) -> None:
    two_comp = _is_two_component(params)
    entry['nComp'] = 2 if two_comp else 1
    primary_suffixes = ('1', '') if two_comp else ('', '1')
    for base, (vkey, ekey, _unit) in SPECTRAL_PARAM_MAP.items():
        record = next(
            (r for r in (_lookup(params, base, s) for s in primary_suffixes) if r is not None),
            None,
        )
        if record is not None:
            value, err_l, err_u = record
            write_astra_param(
                entry, value_key=vkey, err_key=ekey, value=value, err_l=err_l, err_u=err_u,
            )
        if two_comp:
            record = _lookup(params, base, '2')
            if record is not None:
                _write_symmetric(entry, f'{vkey}2', f'{vkey}2Err', record)
    if two_comp and SURFACE_RATIO_PARAM in params:
        _write_symmetric(
            entry, 'surRatio', 'surRatioErr', errors_from_aots_raw(params[SURFACE_RATIO_PARAM]),
        )


def _model_xy(dataset) -> tuple[Any, Any]:
    names = dataset.dtype.names
    wl = dataset['wavelength'] if 'wavelength' in names else dataset[names[0]]
    fl = dataset['flux'] if 'flux' in names else dataset[names[1]]
    return wl, fl


def _apply_model(entry: dict, model_block: Any, bp: BlobPool) -> None:
    if not isinstance(model_block, dict):
        return
    model = model_block.get('model')
    if model is None or not hasattr(model, 'dtype'):
        return
    wl, fl = _model_xy(model)
    entry['b_modelWl'] = bp.add_doubles(list(map(float, wl)))
    entry['b_modelFlux'] = bp.add_doubles(list(map(float, fl)))
    for name, blob_key in _COMPONENT_BLOBS.items():
        dataset = model_block.get(name)
        if dataset is not None and hasattr(dataset, 'dtype'):
            entry[blob_key] = bp.add_doubles(list(map(float, _model_xy(dataset)[1])))


def spectral_fits_from_data(
    data: dict,
    bp: BlobPool,
    *,
    legacy_id: str,
    legacy_is_best: bool,
    external_ids: dict[str, str] | None = None,
) -> list[dict]:
    """
    Build ASTRA spectral fit dicts from an AOTS spectral fit HDF5 dict.

    Multi-fit containers yield one entry per ``FITS/<fit_id>``; ``external_ids``
    maps fit ids back to the ASTRA fit UUIDs they were imported from.
    """
    external_ids = external_ids or {}
    if not is_multi_fit_v2(data, 'spectral_fit'):
        entry: dict[str, Any] = {'id': legacy_id, 'isBestFit': legacy_is_best}
        _apply_model(entry, data.get('MODEL'), bp)
        params = data.get('PARAMETERS')
        if isinstance(params, dict):
            _apply_parameters(entry, params)
        return [entry]

    fits: list[dict] = []
    for fit_meta in list_fits(data, category='spectral_fit'):
        fit_id = fit_meta['id']
        entry = {
            'id': external_ids.get(fit_id) or fit_id,
            'isBestFit': fit_meta['is_best_fit'],
        }
        fit_group = data.get('FITS', {}).get(fit_id, {})
        if isinstance(fit_group, dict):
            _apply_model(entry, fit_group.get('MODEL'), bp)
        _apply_parameters(
            entry, get_fit_parameters_dict(data, fit_id, category='spectral_fit'),
        )
        fits.append(entry)
    return fits
