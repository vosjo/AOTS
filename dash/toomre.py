"""Toomre diagram of a project's stars (Galactic kinematics) with population contours."""

from __future__ import annotations

import math

from bokeh import models as mpl
from bokeh import plotting as bpl

from dash.bokeh_theme import apply_bokeh_figure_theme, resolve_bokeh_theme, themed_field_hover_tool
from dash.kinematic_contours import POPULATIONS, galactocentric, toomre_contour

# Thin disk, thick disk, halo: validated for both plot themes (dataviz
# validate_palette.js, light #f3f6f9 and dark #151f2e surfaces, all pairs).
POPULATION_STYLE = {
    'thin': ('#0072B2', 'Thin disk'),
    'thick': ('#009E73', 'Thick disk'),
    'halo': ('#D55E00', 'Halo'),
}
VELOCITY_NAMES = ('gal_u', 'gal_v', 'gal_w')
PROBABILITY_NAMES = ('p_thin', 'p_thick', 'p_halo')


def _symmetric_error(param) -> float:
    return 0.5 * ((param.error_l or 0.0) + (param.error_u or 0.0))


def toomre_points(project) -> list[dict]:
    """Stars with consensus U, V, W: galactocentric V and sqrt(U^2+W^2) with linearized errors."""
    from analysis.models.parameters import Parameter
    from AOTS.page_urls import star_detail_url

    values: dict[int, dict] = {}
    rows = (
        Parameter.objects.filter(
            star__project=project, average=True, valid=True, component=0,
            name__in=VELOCITY_NAMES + PROBABILITY_NAMES,
        )
        .select_related('star')
    )
    for param in rows:
        values.setdefault(param.star_id, {'star': param.star})[param.name] = param
    points = []
    for entry in values.values():
        if not all(name in entry for name in VELOCITY_NAMES):
            continue
        u, v, w = (entry[name].value for name in VELOCITY_NAMES)
        e_u, e_v, e_w = (_symmetric_error(entry[name]) for name in VELOCITY_NAMES)
        u_gc, v_gc, w_gc = galactocentric(u, v, w)
        s = math.hypot(u_gc, w_gc)
        e_s = math.sqrt((u_gc * e_u) ** 2 + (w_gc * e_w) ** 2) / s if s > 0 else math.hypot(e_u, e_w)
        probabilities = [
            f'{label} {100 * entry[name].value:.0f} %'
            for name, label in zip(PROBABILITY_NAMES, ('thin', 'thick', 'halo'), strict=True) if name in entry
        ]
        star = entry['star']
        points.append({
            'name': star.name, 'url': star_detail_url(project.slug, star.pk),
            'v': v_gc, 'e_v': e_v, 's': s, 'e_s': e_s,
            'populations': ', '.join(probabilities) or '–',
        })
    return sorted(points, key=lambda p: p['name'])


def plot_toomre(project, *, theme=None):
    """Bokeh Toomre diagram, or None when no star has U, V and W."""
    points = toomre_points(project)
    if not points:
        return None
    plot_theme = resolve_bokeh_theme(theme)
    fig = bpl.figure(
        height=420, sizing_mode='stretch_width', tools='pan,box_zoom,wheel_zoom,reset,save',
        toolbar_location='right',
    )
    fig.toolbar.logo = None

    for pop in POPULATIONS:
        color, label = POPULATION_STYLE[pop]
        xs, ys = toomre_contour(pop)
        fig.patch(
            list(xs), list(ys), fill_color=color, fill_alpha=0.10, line_color=color, line_width=2,
            legend_label=f'{label} (2σ)',
        )

    data = {key: [p[key] for p in points] for key in ('name', 'url', 'v', 's', 'populations')}
    data['v_err'] = [f'{p["e_v"]:.1f}' for p in points]
    data['s_err'] = [f'{p["e_s"]:.1f}' for p in points]
    fig.segment(
        [p['v'] - p['e_v'] for p in points], [p['s'] for p in points],
        [p['v'] + p['e_v'] for p in points], [p['s'] for p in points],
        line_color=plot_theme.error_line, line_width=1.5,
    )
    fig.segment(
        [p['v'] for p in points], [max(0.0, p['s'] - p['e_s']) for p in points],
        [p['v'] for p in points], [p['s'] + p['e_s'] for p in points],
        line_color=plot_theme.error_line, line_width=1.5,
    )
    stars = fig.scatter(
        'v', 's', source=bpl.ColumnDataSource(data), size=9, marker='circle',
        fill_color=plot_theme.star_line, line_color=plot_theme.plot_background, line_width=2,
        legend_label='Stars',
    )
    fig.add_tools(themed_field_hover_tool(
        renderers=[stars],
        tooltips=[
            ('', '@name'), ('V', '@v{0.0} ± @v_err km/s'), ('√(U²+W²)', '@s{0.0} ± @s_err km/s'),
            ('populations', '@populations'), ('', 'click to open'),
        ],
        theme=plot_theme,
    ))
    fig.add_tools(mpl.TapTool(renderers=[stars], callback=mpl.OpenURL(url='@url')))

    fig.xaxis.axis_label = 'V (galactocentric) [km/s]'
    fig.yaxis.axis_label = '√(U² + W²) (galactocentric) [km/s]'
    fig.y_range.start = 0
    fig.legend.location = 'top_left'

    from analysis.auxil.plot_analyses import enable_legend_toggle

    enable_legend_toggle(fig, plot_theme)
    apply_bokeh_figure_theme(fig, plot_theme)
    return fig
