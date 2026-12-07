"""Element abundances of a star for the star page: table rows and the abundance pattern plot."""

from __future__ import annotations

COMPONENT_NAMES = {0: 'System', 1: 'Primary', 2: 'Secondary'}

# Component colours, validated for both plot themes (dataviz validate_palette.js):
# light surface #f3f6f9, dark surface #151f2e; secondary has its own dark step.
COMPONENT_COLORS = {
    'light': {0: '#009E73', 1: '#0072B2', 2: '#E69F00'},
    'dark': {0: '#009E73', 1: '#0072B2', 2: '#D18F00'},
}


def _shown_parameter(star, name: str, component: int):
    """The consensus value, else (only limits or fixed values) the most informative one."""
    from django.db.models.functions import Abs

    from analysis.models.parameters import Parameter
    from analysis.services.parameter_consensus import get_consensus_parameter

    consensus = get_consensus_parameter(star, name, component=component)
    if consensus is not None and consensus.valid:
        return consensus, True
    candidate = (
        Parameter.objects.filter(star=star, name=name, component=component, average=False, valid=True)
        .order_by('fixed', Abs('limit').desc(), 'pk')
        .first()
    )
    return candidate, False


def star_abundances(star) -> dict | None:
    """
    Per element (by atomic number) and component: log n(X)/n_total and [X/H],
    with limits and fixed values marked; None without any abundance.
    """
    from analysis.models.default_values import format_errors, round_value, rounding_error
    from analysis.models.elements import ABUNDANCE_PARAMETERS, ELEMENTS
    from analysis.models.parameters import Parameter
    from analysis.services.parameter_consensus import (
        consensus_provenance_display,
        provenance_label_for_parameter,
    )

    present = set(
        Parameter.objects.filter(star=star, name__in=ABUNDANCE_PARAMETERS, average=False, valid=True)
        .values_list('name', 'component')
    )
    if not present:
        return None
    components = sorted({component for _name, component in present})
    rows = []
    for element in ELEMENTS:
        cells = {}
        for component in components:
            if (element.parameter, component) not in present:
                continue
            param, is_consensus = _shown_parameter(star, element.parameter, component)
            if param is None:
                continue
            x_h = param.value - element.solar_log_n
            err = rounding_error(param.error_l, param.error_u)
            if param.limit:
                display = f'{"<" if param.limit < 0 else ">"} {round_value(x_h, element.parameter, err)}'
            elif param.fixed:
                display = f'{round_value(x_h, element.parameter)} (fixed)'
            else:
                display = f'{round_value(x_h, element.parameter, err)} {format_errors(param.error_l, param.error_u, element.parameter)}'
            cells[str(component)] = {
                'x_h': x_h,
                'error_l': param.error_l,
                'error_u': param.error_u,
                'limit': param.limit,
                'fixed': param.fixed,
                'display': display,
                'log_n': param.display_value(),
                'provenance': (
                    consensus_provenance_display(star, param, element.parameter, component=component)
                    if is_consensus else provenance_label_for_parameter(param)
                ) or '',
            }
        if cells:
            rows.append({'element': element.display, 'z': element.z, 'cells': cells})
    return {
        'components': [{'key': str(c), 'label': COMPONENT_NAMES.get(c, str(c))} for c in components],
        'rows': rows,
    }


def plot_abundance_pattern(abundances: dict, *, theme=None):
    """
    [X/H] per element (x by atomic number order), one colour per component;
    measurements with error bars, upper/lower limits as down/up triangles,
    fixed values hollow; dashed line at the solar value.
    """
    from bokeh import plotting as bpl
    from bokeh.models import FixedTicker, Span

    from analysis.auxil.plot_analyses import enable_legend_toggle, plot_errorbars
    from dash.bokeh_theme import (
        apply_bokeh_figure_theme,
        resolve_bokeh_theme,
        themed_field_hover_tool,
    )

    plot_theme = resolve_bokeh_theme(theme)
    mode = 'light' if theme == 'light' else 'dark'
    colors = COMPONENT_COLORS[mode]
    rows = abundances['rows']
    components = [c['key'] for c in abundances['components']]
    labels = {c['key']: c['label'] for c in abundances['components']}
    # Side by side within an element, so components never hide each other.
    offsets = {key: (i - (len(components) - 1) / 2) * 0.18 for i, key in enumerate(components)}

    fig = bpl.figure(
        height=320, sizing_mode='stretch_width', tools='pan,box_zoom,wheel_zoom,reset',
        toolbar_location='right', x_range=(-0.6, len(rows) - 0.4),
    )
    fig.toolbar.logo = None
    fig.add_layout(Span(location=0, dimension='width', line_dash='dashed', line_width=1, line_color=plot_theme.error_line))

    hover_renderers = []
    kinds = (
        ('measured', 'circle', lambda c: not c['limit'] and not c['fixed'], ''),
        ('fixed', 'circle', lambda c: not c['limit'] and c['fixed'], ' fixed'),
        ('upper', 'inverted_triangle', lambda c: c['limit'] < 0, ' upper limit'),
        ('lower', 'triangle', lambda c: c['limit'] > 0, ' lower limit'),
    )
    for key in components:
        color = colors.get(int(key), colors[1])
        for _kind, marker, select, suffix in kinds:
            pts = [(i, row, row['cells'][key]) for i, row in enumerate(rows) if key in row['cells'] and select(row['cells'][key])]
            if not pts:
                continue
            data = {
                'x': [i + offsets[key] for i, _r, _c in pts],
                'y': [c['x_h'] for _i, _r, c in pts],
                'element': [r['element'] for _i, r, _c in pts],
                'value': [c['display'] for _i, _r, c in pts],
                'log_n': [c['log_n'] for _i, _r, c in pts],
                'source': [c['provenance'] for _i, _r, c in pts],
                'component': [labels[key]] * len(pts),
            }
            renderer = fig.scatter(
                'x', 'y', source=bpl.ColumnDataSource(data), marker=marker, size=10,
                fill_color=color, line_color=color, line_width=2,
                fill_alpha=0.0 if suffix == ' fixed' else 0.85, legend_label=labels[key],
            )
            hover_renderers.append(renderer)
            if not suffix:
                errs = [0.5 * (c['error_l'] + c['error_u']) for _i, _r, c in pts]
                if any(errs):
                    plot_errorbars(fig, data['x'], data['y'], errs, color=color, legend_label=labels[key])

    fig.xaxis.ticker = FixedTicker(ticks=list(range(len(rows))))
    fig.xaxis.major_label_overrides = {i: row['element'] for i, row in enumerate(rows)}
    fig.xgrid.visible = False
    fig.xaxis.axis_label = 'Element'
    fig.yaxis.axis_label = '[X/H] (dex)'
    fig.add_tools(themed_field_hover_tool(
        renderers=hover_renderers,
        tooltips=[('', '@element · @component'), ('[X/H]', '@value'), ('log n/n_tot', '@log_n'), ('source', '@source')],
        theme=plot_theme,
    ))
    if len(components) > 1:
        enable_legend_toggle(fig, plot_theme)
        fig.legend.location = 'top_left'
        fig.legend.orientation = 'horizontal'
    elif fig.legend:
        fig.legend.visible = False
    apply_bokeh_figure_theme(fig, plot_theme)
    return fig
