"""Data-quality indicators of a star for the star page (Gaia astrometry, TESS crowding)."""

from __future__ import annotations

# RUWE above ~1.4 marks a poor single-star astrometric fit (often an unresolved binary).
RUWE_LIMIT = 1.4
# CROWDSAP below this: a noticeable part of the TESS aperture flux comes from other stars.
CROWDSAP_LIMIT = 0.8


def star_quality(star) -> list[dict] | None:
    """Rows (label, value, note, warn) of the star's quality indicators; None without any."""
    from analysis.models.default_values import QUALITY_PARAMETERS, round_value
    from analysis.parameter_labels import parameter_label_with_unit
    from analysis.services.parameter_consensus import (
        consensus_provenance_display,
        get_consensus_parameter,
    )

    rows = []
    for name in QUALITY_PARAMETERS:
        param = get_consensus_parameter(star, name, component=0)
        if param is None or not param.valid:
            continue
        value = param.value
        note, warn = '', False
        if name == 'ruwe':
            warn = value > RUWE_LIMIT
            note = 'poor single-star astrometric fit (e.g. unresolved binary)' if warn else 'single-star fit is fine'
        elif name == 'tess_crowdsap':
            warn = value < CROWDSAP_LIMIT
            note = f'{100 * value:.1f} % of the TESS aperture flux is from the target'
        rows.append({
            'name': name,
            'label': parameter_label_with_unit(name, param.unit),
            'value': f'{round_value(value, name)}',
            'note': note,
            'warn': warn,
            'provenance': consensus_provenance_display(star, param, name, component=0) or '',
        })
    return rows or None
