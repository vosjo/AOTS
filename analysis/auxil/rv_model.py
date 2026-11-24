"""
Keplerian radial-velocity model for plotting fits that store no model curve.

Follows the convention ASTRA uses (and AOTS exports to ASTRA): phase 0 is the
epoch T0, i.e. periastron passage for eccentric orbits; circular orbits use
RV = gamma + K sin(2 pi phase). SB2 secondaries move in antiphase with K2.
"""

from __future__ import annotations

from typing import Any

import numpy as np

# AOTS parameter names per model quantity, first match wins.
_PARAM_NAMES = {
    'p': ('p',),
    't0': ('t0', 't00'),
    'phi': ('phi',),
    'e': ('e',),
    'omega': ('omega',),
    'k1': ('k1', 'k'),
    'k2': ('k2',),
    'gamma': ('v01', 'v0'),
}


def _value(raw: Any) -> float | None:
    if isinstance(raw, dict):
        value = raw.get('value')
    elif hasattr(raw, 'dtype') and getattr(raw.dtype, 'names', None) and 'value' in raw.dtype.names:
        value = raw['value'][0]
    else:
        value = raw
    try:
        value = float(np.asarray(value).ravel()[0])
    except (TypeError, ValueError, IndexError):
        return None
    return value if np.isfinite(value) else None


def rv_orbit_from_parameters(params: dict, *, reference_time: float | None = None) -> dict | None:
    """
    Orbit for :func:`rv_model` from fit PARAMETERS, or None if incomplete.

    Fits imported from ASTRA before T0 was converted only carry the phase
    ``phi`` relative to the earliest RV point; ``reference_time`` (that point's
    time) recovers T0 for them.
    """
    values = {}
    for key, names in _PARAM_NAMES.items():
        values[key] = next((v for v in (_value(params[n]) for n in names if n in params) if v is not None), None)

    p, k1 = values['p'], values['k1']
    if not p or p <= 0 or k1 is None:
        return None
    e = values['e'] or 0.0
    t0 = values['t0']
    if (not t0 or t0 <= 0) and values['phi'] is not None and reference_time:
        sign = -1.0 if e > 0 else 1.0
        t0 = reference_time - sign * values['phi'] * p
    if not t0 or t0 <= 0:
        return None
    return {
        'p': p,
        't0': t0,
        'e': e,
        'omega': values['omega'] or 0.0,
        'k1': k1,
        'k2': values['k2'] if values['k2'] and values['k2'] > 0 else None,
        'gamma': values['gamma'] or 0.0,
    }


def orbital_phase(time: np.ndarray, orbit: dict) -> np.ndarray:
    return np.mod((np.asarray(time, dtype=float) - orbit['t0']) / orbit['p'], 1.0)


def _true_anomaly(mean_anomaly: np.ndarray, e: float) -> np.ndarray:
    eccentric = np.array(mean_anomaly, dtype=float)
    for _ in range(50):
        step = (eccentric - e * np.sin(eccentric) - mean_anomaly) / (1.0 - e * np.cos(eccentric))
        eccentric -= step
        if np.all(np.abs(step) < 1e-12):
            break
    return 2.0 * np.arctan2(np.sqrt(1.0 + e) * np.sin(eccentric / 2.0), np.sqrt(1.0 - e) * np.cos(eccentric / 2.0))


def rv_at_phase(phase: np.ndarray, orbit: dict, component: int = 1) -> np.ndarray:
    """RV of a component; NaN for the secondary of an SB1 orbit (no K2)."""
    mean_anomaly = 2.0 * np.pi * np.asarray(phase, dtype=float)
    if component == 2 and orbit['k2'] is None:
        return np.full(mean_anomaly.shape, np.nan)
    e = orbit['e']
    if 0.0 < e < 1.0:
        w = np.radians(orbit['omega'])
        unit = np.cos(_true_anomaly(mean_anomaly, e) + w) + e * np.cos(w)
    else:
        unit = np.sin(mean_anomaly)
    amplitude = -orbit['k2'] if component == 2 else orbit['k1']
    return orbit['gamma'] + amplitude * unit


def rv_model(time: np.ndarray, orbit: dict, component: int = 1) -> np.ndarray:
    return rv_at_phase(orbital_phase(time, orbit), orbit, component)


def model_time_grid(times: np.ndarray, orbit: dict, points_per_cycle: int = 200) -> np.ndarray:
    """
    Model times around the measurements, one orbit wide each, NaN-separated.

    Data often span decades (thousands of orbits); sampling every orbit would
    be huge, so the curve is drawn only where there are measurements.
    """
    p = orbit['p']
    times = np.sort(np.asarray(times, dtype=float)[np.isfinite(times)])
    if not times.size:
        return times
    windows: list[list[float]] = []
    for t in times:
        if windows and t - p / 2 <= windows[-1][1]:
            windows[-1][1] = t + p / 2
        else:
            windows.append([t - p / 2, t + p / 2])
    parts = []
    for start, end in windows:
        n = max(int(np.ceil((end - start) / p * points_per_cycle)), 2)
        parts.append(np.linspace(start, end, n))
        parts.append(np.array([np.nan]))
    return np.concatenate(parts[:-1])
