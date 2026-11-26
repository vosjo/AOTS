"""ASTRA RV container → AOTS RV curve HDF5 v2."""

from __future__ import annotations

import os
import tempfile
import uuid
from typing import Any

import numpy as np

from analysis.auxil.rv_hdf5 import write_rv_curve_v2
from interop.astra_errors import finite_astra_value, read_astra_param_errors
from interop.parameter_map import map_parameter_name


def _rv_point_component(point: dict) -> int:
    """ASTRA stellar component of an RV point: 1 = primary, 2 = secondary (SB2)."""
    try:
        return 2 if int(point.get('component') or 1) >= 2 else 1
    except (TypeError, ValueError):
        return 1


def _rv_point_time(point: dict) -> float:
    time_obj = point.get('time') or {}
    if isinstance(time_obj, dict) and time_obj.get('bjd') is not None:
        return float(time_obj['bjd'])
    return float(point.get('bjd') or 0.0)


def _epoch_from_phase(rv_fit: dict, t_ref: float | None) -> tuple[float, float, float, str] | None:
    """
    T0 (BJD of phase 0) from ASTRA's phase offset.

    ASTRA leaves t0 unset and stores phi relative to the earliest RV point
    (RVFit::getT0BJD); eccentric fits fold with the opposite sign.
    """
    phi = finite_astra_value(rv_fit.get('phi'))
    period = finite_astra_value(rv_fit.get('period'))
    if phi is None or not period or period <= 0 or not t_ref:
        return None
    sign = -1.0 if rv_fit.get('eccentric') else 1.0
    _, err_l, err_u = read_astra_param_errors(rv_fit, 'phiErr')
    return t_ref - sign * phi * period, err_l * period, err_u * period, 'd'


def _fit_label(rv_fit: dict, fit_id: str) -> str:
    """Method plus ASTRA's fit statistics, shown when choosing between fits."""
    label = rv_fit.get('method') or rv_fit.get('label') or fit_id
    stats = []
    rms = finite_astra_value(rv_fit.get('rms'))
    chi2 = finite_astra_value(rv_fit.get('chi2'))
    if rms:
        stats.append(f'rms {rms:.2f} km/s')
    if chi2:
        stats.append(f'χ² {chi2:.1f}')
    return f'{label} · {", ".join(stats)}' if stats else label


def _fit_parameters(rv_fit: dict, *, t_ref: float | None = None) -> dict[str, tuple[float, float, float, str]]:
    mapping = {
        'K': ('KErr', 'km/s'),
        'K2': ('K2Err', 'km/s'),
        'gamma': ('gammaErr', 'km/s'),
        'period': ('periodErr', 'd'),
        't0': ('t0Err', 'd'),
        'phi': ('phiErr', ''),
        'ecc': ('eccErr', ''),
        'omega': ('omegaErr', 'deg'),
    }
    parameters: dict[str, tuple[float, float, float, str]] = {}
    for astra_key, (err_key, unit) in mapping.items():
        # ASTRA writes unset values as null (e.g. K2 of every SB1 fit).
        value = finite_astra_value(rv_fit.get(astra_key))
        if value is None:
            continue
        # ASTRA writes 0 for an unset period or epoch.
        if astra_key in ('period', 't0') and value <= 0:
            continue
        _, err_l, err_u = read_astra_param_errors(rv_fit, err_key)
        mapped = map_parameter_name(astra_key)
        if mapped:
            base, comp = mapped
            pname = base if comp == 0 else f'{base}{comp}'
            parameters[pname] = (value, err_l, err_u, unit)
    if 't0' not in parameters:
        epoch = _epoch_from_phase(rv_fit, t_ref)
        if epoch is not None:
            parameters['t0'] = epoch
    return parameters


def build_rv_hdf5(
    rv_container: dict,
    *,
    star_name: str,
    ra: float,
    dec: float,
    output_path: str | None = None,
) -> str:
    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)

    points = rv_container.get('points') or []
    times, rvs, errs, err_sys, components, flagged = [], [], [], [], [], []
    for pt in points:
        times.append(_rv_point_time(pt))
        rvs.append(float(pt.get('rv', 0) or 0))
        errs.append(float(pt.get('errFormal', pt.get('err', 0)) or 0))
        err_sys.append(finite_astra_value(pt.get('errSys')) or 0.0)
        components.append(_rv_point_component(pt))
        flagged.append(1.0 if pt.get('flagged') else 0.0)

    measurements = None
    if times:
        measurements = {
            'time': np.asarray(times, dtype=float),
            'rv': np.asarray(rvs, dtype=float),
            'err_formal': np.asarray(errs, dtype=float),
        }
        # Optional columns only when used, so plain curves keep three columns.
        if any(err_sys):
            measurements['err_sys'] = np.asarray(err_sys, dtype=float)
        if any(c == 2 for c in components):
            measurements['component'] = np.asarray(components, dtype=float)
        if any(flagged):
            measurements['flagged'] = np.asarray(flagged, dtype=float)

    finite_times = [t for t in times if np.isfinite(t) and t > 0]
    t_ref = min(finite_times) if finite_times else None
    fits_out: list[dict[str, Any]] = []
    for rv_fit in rv_container.get('fits') or []:
        fit_id = rv_fit.get('id') or str(uuid.uuid4())
        fits_out.append({
            'id': fit_id,
            'label': _fit_label(rv_fit, fit_id),
            'is_best_fit': bool(rv_fit.get('isBestFit')),
            'method': rv_fit.get('method') or '',
            'parameters': _fit_parameters(rv_fit, t_ref=t_ref),
        })

    write_rv_curve_v2(
        output_path,
        measurements=measurements,
        fits=fits_out,
        systemname=star_name,
        ra=ra,
        dec=dec,
        name=f'RV curve — {star_name}',
    )
    return output_path
