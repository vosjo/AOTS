"""The adopted evolutionary-track fit of a star for the star page (ASTRA format 1.2)."""

from __future__ import annotations

PLANES = {'hrd': 'HRD (Teff, L)', 'kiel': 'Kiel (Teff, log g)'}


def star_tracks(star) -> dict | None:
    """Values of the adopted track fit plus its setup; None without one."""
    from analysis.models.default_values import TRACK_PARAMETERS
    from analysis.parameter_labels import parameter_label_with_unit
    from analysis.services.parameter_consensus import get_consensus_parameter

    rows = []
    for name in TRACK_PARAMETERS:
        param = get_consensus_parameter(star, name, component=1)
        if param is not None and param.valid:
            rows.append({'name': name, 'label': parameter_label_with_unit(name, param.unit), 'value': param.display_value()})
    if not rows:
        return None
    try:
        from interop.originals import star_original_payload

        trk = star_original_payload(star).get('trk') or {}
    except ImportError:   # pragma: no cover - interop is part of AOTS
        trk = {}
    plane = str(trk.get('plane') or '')
    frac = trk.get('fracPostEhb')
    return {
        'rows': rows,
        'family': str(trk.get('family') or ''),
        'plane': PLANES.get(plane.lower(), plane),
        'inputs': str(trk.get('inputs') or ''),
        'stale': bool(trk.get('stale')),
        'bounded': str(trk.get('bounded') or ''),
        'frac_post_ehb': frac if isinstance(frac, (int, float)) else None,
    }
