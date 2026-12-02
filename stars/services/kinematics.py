"""Galactic kinematics of a star for the star page (from its consensus parameters)."""

from __future__ import annotations

import math


def _symmetric_error(param) -> float:
    return 0.5 * ((param.error_l or 0.0) + (param.error_u or 0.0))


def star_kinematics(star) -> dict | None:
    """
    Velocities, position and population probabilities, plus the total
    heliocentric space velocity |v| and the galactocentric radius R; None
    without any kinematic parameter.
    """
    from analysis.models.default_values import KINEMATIC_PARAMETERS, format_value_with_errors
    from analysis.parameter_labels import parameter_label_with_unit, unit_display_name
    from analysis.services.parameter_consensus import (
        consensus_provenance_display,
        get_consensus_parameter,
    )

    params = {}
    for name in KINEMATIC_PARAMETERS:
        param = get_consensus_parameter(star, name, component=0)
        if param is not None and param.valid:
            params[name] = param
    if not params:
        return None

    def row(name, label, unit, value):
        return {'name': name, 'label': label, 'unit_display': unit_display_name(unit), 'value': value}

    def param_row(name):
        param = params[name]
        return dict(
            row(name, parameter_label_with_unit(name, param.unit), param.unit, param.display_value()),
            provenance=consensus_provenance_display(star, param, name, component=0) or '',
        )

    def combined(key, names, label, unit, rounding_name):
        """Root sum of squares of the components, error propagated linearly."""
        if not all(n in params for n in names):
            return None
        values = [params[n].value for n in names]
        total = math.sqrt(sum(v * v for v in values))
        if total == 0:
            return None
        error = math.sqrt(sum((v * _symmetric_error(params[n])) ** 2 for v, n in zip(values, names, strict=True))) / total
        return row(key, label, unit, format_value_with_errors(total, error, error, rounding_name))

    velocity = [param_row(n) for n in ('gal_u', 'gal_v', 'gal_w') if n in params]
    speed = combined('speed', ('gal_u', 'gal_v', 'gal_w'), 'Space velocity |v| (heliocentric) [km/s]', 'km/s', 'gal_u')
    if speed:
        velocity.append(speed)
    position = [param_row(n) for n in ('gal_x', 'gal_y', 'gal_z') if n in params]
    radius = combined('radius', ('gal_x', 'gal_y'), 'Galactocentric radius R [kpc]', 'kpc', 'gal_x')
    if radius:
        position.append(radius)
    populations = [param_row(n) for n in ('p_thin', 'p_thick', 'p_halo') if n in params]
    return {'velocity': velocity, 'position': position, 'populations': populations}
