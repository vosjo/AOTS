"""
collection of all necessary bokeh plotting functions for analysis methods
"""

import traceback

import h5py
import numpy as np
from bokeh import models as mpl
from bokeh import plotting as bpl

from analysis.auxil.plot_axis_labels import resolve_axis_labels
from dash.bokeh_theme import (
    apply_bokeh_figure_theme,
    resolve_bokeh_theme,
    themed_field_hover_tool,
    themed_status_label,
)


def _finish_figure(fig, theme):
    apply_bokeh_figure_theme(fig, resolve_bokeh_theme(theme))
    return fig


def _finish_figures(figures, theme):
    plot_theme = resolve_bokeh_theme(theme)
    for fig in figures.values():
        apply_bokeh_figure_theme(fig, plot_theme)
    return figures


def plot_errorbars(fig, x, y, e, **kwargs):
    """
    Plot errorbars on a bokeh plot
    """
    err_xs, err_ys = [], []
    for xi, yi, yerr in zip(x, y, e, strict=False):
        err_xs.append((xi, xi))
        err_ys.append((yi - yerr, yi + yerr))
    fig.multi_line(err_xs, err_ys, **kwargs)


def get_attr(dataset, attr, default=None):
    """
    Function necessary to deal with the weird bytes storages of strings in hdf5s
    """
    if not dataset.attrs.__contains__(attr):
        return default

    attr = dataset.attrs.get(attr)
    if isinstance(attr, bytes):
        return attr.decode("ascii")
    else:
        return attr


# Okabe–Ito colours: distinct for colour-blind readers and on both themes.
MODEL_COLORS = ('#D55E00', '#0072B2', '#E69F00', '#CC79A7', '#009E73', '#56B4E9')
DATA_EXTRA_COLORS = ('#009E73', '#CC79A7', '#56B4E9')
PLOTTED_DATATYPES = ('continuous', 'discrete', 'mask')

# Spectral-fit context series (interop.converters.spectral_fit): fixed styles,
# listed in the legend but hidden until clicked, so the fit itself stays readable.
CONTEXT_SERIES_STYLES = {
    'continuum': ('#009E73', 'dashed'),   # bluish green: apart from the neutral observed data
    'telluric': ('#56B4E9', 'dotted'),
}
FIT_MASK_FILL = '#888888'
# The continuum is smooth: this many points draw it, whatever the pixel count.
CONTINUUM_PLOT_POINTS = 5000


# Photometry sources in SED plots (Okabe-Ito based; readable on light and dark themes).
SOURCE_COLORS = ('#0072B2', '#E69F00', '#009E73', '#CC79A7', '#D55E00', '#56B4E9', '#999999', '#882255')


def _decode_band(value) -> str:
    return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else str(value)


def _photometry_source(band: str) -> str:
    """Survey of a band label: "Gaia GBP" (ASTRA) or "GAIA3.BP" (AOTS) -> "Gaia" / "GAIA3"."""
    band = band.strip()
    if ' ' in band:
        return band.split()[0]
    if '.' in band:
        return band.split('.')[0]
    return band or 'Unknown'


def _is_photometry(dataset) -> bool:
    return 'photband' in (dataset.dtype.names or ())


def _plot_photometry_by_source(
    fig, name, dataset, *, colors, plot_theme, x_label=None, y_label=None, size=7,
):
    """
    Observed SED photometry, one legend entry per source (Gaia, 2MASS, ...).
    Points flagged in the fit (dataset "..._flagged") are drawn hollow.
    """
    xpar = get_attr(dataset, 'xpar', 'x')
    ypar = get_attr(dataset, 'ypar', 'y')
    flagged = bool(get_attr(dataset, 'flagged', False)) or name.endswith('flagged')
    x = np.asarray(dataset[xpar], dtype=float)
    y = np.asarray(dataset[ypar], dtype=float)
    has_err = ypar + '_err' in dataset.dtype.names
    yerr = np.asarray(dataset[ypar + '_err'], dtype=float) if has_err else None
    bands = np.array([_decode_band(b) for b in dataset['photband']])
    sources = np.array([_photometry_source(b) for b in bands])

    renderers = []
    for source in sorted(set(sources), key=str.lower):
        sel = sources == source
        color = colors.setdefault(source, SOURCE_COLORS[len(colors) % len(SOURCE_COLORS)])
        label = f'{source} (flagged)' if flagged else source
        data = {'x': x[sel], 'y': y[sel], 'band': bands[sel]}
        if has_err:
            data['yerr'] = yerr[sel]
        renderers.append(fig.scatter(
            'x', 'y', source=bpl.ColumnDataSource(data), marker='circle', size=size, color=color,
            fill_alpha=0.0 if flagged else 0.8, line_width=1.5, legend_label=label,
        ))
        if has_err:
            plot_errorbars(fig, x[sel], y[sel], yerr[sel], line_width=1, color=color, legend_label=label)
    if x_label is not None and renderers:
        tooltips = [('band', '@band'), (x_label, '@x'), (y_label, '@y ± @yerr' if has_err else '@y')]
        fig.add_tools(themed_field_hover_tool(renderers=renderers, tooltips=tooltips, theme=plot_theme))


def _finite_bounds(*arrays) -> tuple[float, float] | None:
    values = [np.asarray(a, dtype=float) for a in arrays if a is not None]
    values = [v[np.isfinite(v)] for v in values]
    values = [v for v in values if v.size]
    if not values:
        return None
    lo = min(float(v.min()) for v in values)
    hi = max(float(v.max()) for v in values)
    pad = 0.05 * (hi - lo or abs(hi) or 1.0)
    return lo - pad, hi + pad


def _fit_mask_bounds(hdf, models) -> tuple[float, float] | None:
    """Vertical extent for masked regions: the observed data and the total model."""
    arrays = []
    for group in (hdf['DATA'] if 'DATA' in hdf else None, models):
        if group is None:
            continue
        for name, dataset in group.items():
            if not hasattr(dataset, 'dtype') or not dataset.dtype.names:
                continue
            if group is models and name != 'model':
                continue
            ypar = get_attr(dataset, 'ypar', 'y')
            if ypar in dataset.dtype.names:
                arrays.append(dataset[ypar])
    return _finite_bounds(*arrays)


def _plot_fit_mask(fig, dataset, bounds, legend):
    """Shade the wavelength runs a fit ignored (mask value 0)."""
    if bounds is None:
        return
    x = np.asarray(dataset[get_attr(dataset, 'xpar', 'x')], dtype=float)
    used = np.asarray(dataset[get_attr(dataset, 'ypar', 'y')], dtype=float) > 0
    if x.size < 2 or used.all():
        return
    edges = np.concatenate(([x[0]], 0.5 * (x[1:] + x[:-1]), [x[-1]]))
    ignored = np.concatenate(([False], ~used, [False])).astype(int)
    starts = np.flatnonzero(np.diff(ignored) == 1)
    stops = np.flatnonzero(np.diff(ignored) == -1)
    fig.quad(
        left=edges[starts], right=edges[stops], bottom=bounds[0], top=bounds[1],
        fill_color=FIT_MASK_FILL, fill_alpha=0.18, line_alpha=0, legend_label=legend,
        level='underlay',
    )


def _plotted_items(group):
    """Drawn datasets of a DATA/MODEL group, the total model first (h5py sorts by name)."""
    items = [
        (name, dataset) for name, dataset in group.items()
        if get_attr(dataset, 'datatype', None) in PLOTTED_DATATYPES
    ]
    return sorted(items, key=lambda item: item[0] != 'model')


def _series_style(name, index, mode, plot_theme):
    """Colour and dash for a series: observations neutral, models in palette colours."""
    if mode != 'DATA' and name in CONTEXT_SERIES_STYLES:
        return CONTEXT_SERIES_STYLES[name]
    if mode == 'DATA':
        color = plot_theme.star_line if index == 0 else DATA_EXTRA_COLORS[(index - 1) % len(DATA_EXTRA_COLORS)]
        return color, 'solid'
    # Per-component models (two-component spectral fits) are dashed.
    dash = 'dashed' if name.startswith('component_') else 'solid'
    return MODEL_COLORS[index % len(MODEL_COLORS)], dash


# BokehJS sets "cursor: auto" on legend labels, so only the glyph showed the
# pointer; make the whole entry look clickable and react to hover.
_LEGEND_TOGGLE_CSS = """
:host(.bk-interactive) .bk-item,
:host(.bk-interactive) .bk-label { cursor: pointer; }
:host(.bk-interactive) .bk-item { border-radius: 3px; transition: background-color 0.1s; }
:host(.bk-interactive) .bk-item:hover { background-color: rgba(127, 127, 127, 0.22); }
.bk-item.bk-inactive .bk-label { text-decoration: line-through; }
"""


def enable_legend_toggle(fig, plot_theme):
    """Click a legend entry to hide/show its series; hidden entries are dimmed."""
    if not fig.legend:
        return
    from bokeh.models import InlineStyleSheet

    fig.legend.click_policy = 'hide'
    fig.legend.inactive_fill_color = plot_theme.plot_border
    fig.legend.inactive_fill_alpha = 0.75
    fig.legend.stylesheets = [InlineStyleSheet(css=_LEGEND_TOGGLE_CSS)]


def _axis_types(hdf, category=None):
    """Resolve Bokeh axis types; RV curves must stay linear (negative RVs, phase)."""
    from analysis.categories import AnalysisCategory

    if category == AnalysisCategory.RV_CURVE:
        return 'linear', 'linear'
    xscale = (
        get_attr(hdf['DATA'], 'xscale', default='linear') if 'DATA' in hdf else 'linear'
    )
    yscale = (
        get_attr(hdf['DATA'], 'yscale', default='linear') if 'DATA' in hdf else 'linear'
    )
    return xscale, yscale


def _default_display_fit(hdf):
    """
    Fit shown when none is chosen: the best (adopted) fit, also when ASTRA
    flagged it as bad (that only keeps its RVs out); without one, the first
    unflagged fit.
    """
    fits = hdf['FITS']
    best = hdf.attrs.get('best_fit_id')
    if isinstance(best, bytes):
        best = best.decode('utf-8', errors='replace')
    ids = list(fits)
    if best in fits:
        return best
    marked_best = [fid for fid in ids if bool(fits[fid].attrs.get('isBestFit', False))]
    unflagged = [fid for fid in ids if not bool(fits[fid].attrs.get('isFlagged', False))]
    return (marked_best or unflagged or ids)[0]


def _resolve_model_group(hdf, fit_id=None):
    """Return MODEL group from root or from FITS/<fit_id>/ for multi-fit v2."""
    if 'FITS' in hdf and len(hdf['FITS']) > 0:
        chosen = fit_id
        if not chosen or chosen not in hdf['FITS']:
            chosen = _default_display_fit(hdf)
        if chosen and chosen in hdf['FITS'] and 'MODEL' in hdf['FITS'][chosen]:
            return hdf['FITS'][chosen]['MODEL']
        for fid in hdf['FITS']:
            if 'MODEL' in hdf['FITS'][fid]:
                return hdf['FITS'][fid]['MODEL']
    if 'MODEL' in hdf:
        return hdf['MODEL']
    # ISIS SED layout: the model curve is master/sed (see sed_hdf5.ISIS_MODEL_ATTRS).
    if 'master' in hdf and 'sed' in hdf['master']:
        return hdf['master']
    return None


def plot_generic(datafile, *, theme=None, category=None, fit_id=None):
    """
    Generic plotting interface
    will plot the data and models as lines or circles/square.
    """
    hdf = h5py.File(datafile, "r")

    xscale, yscale = _axis_types(hdf, category=category)

    x_label, y_label = resolve_axis_labels(hdf, category=category)

    fig = bpl.figure(
        width=600,
        height=400,
        sizing_mode='scale_width',
        toolbar_location=None,
        x_axis_type=xscale,
        y_axis_type=yscale,
    )
    plot_theme = resolve_bokeh_theme(theme)
    source_colors: dict[str, str] = {}

    def plot(data, mode="DATA"):
        # Other datatypes (e.g. "auxiliary" light fractions) are stored, not drawn.
        for i, (name, dataset) in enumerate(_plotted_items(data)):
            if mode == "DATA" and _is_photometry(dataset):
                _plot_photometry_by_source(
                    fig, name, dataset, colors=source_colors, plot_theme=plot_theme, size=6,
                )
                continue
            color, line_dash = _series_style(name, i, mode, plot_theme)
            xpar = get_attr(dataset, "xpar", "x")
            ypar = get_attr(dataset, "ypar", "y")
            legend = get_attr(dataset, 'label', None) or name

            lim = [
                get_attr(dataset, "xmin", -np.inf),
                get_attr(dataset, "xmax", +np.inf),
            ]
            s = np.where((dataset[xpar] > lim[0]) & (dataset[xpar] < lim[1]))

            if get_attr(dataset, "datatype", None) == "mask":
                if mode == "MODEL":
                    _plot_fit_mask(fig, dataset, _fit_mask_bounds(hdf, data), legend)
                continue

            if mode == "MODEL" and name in CONTEXT_SERIES_STYLES:
                continue   # the small plot gives an overview; context is on the detail page

            if get_attr(dataset, "datatype", None) == "continuous":
                fig.line(
                    dataset[xpar][s],
                    dataset[ypar][s],
                    color=color,
                    line_dash=line_dash,
                    legend_label=legend,
                )
                continue

            fig.scatter(
                dataset[xpar][s],
                dataset[ypar][s],
                marker="circle" if mode == "DATA" else "x",
                color=color,
                legend_label=legend,
                size=6 if mode == "DATA" else 8,
            )
            if ypar + "_err" in dataset.dtype.names:
                plot_errorbars(
                    fig,
                    dataset[xpar],
                    dataset[ypar],
                    dataset[ypar + "_err"],
                    color=color,
                    legend_label=legend,
                )

    # -- plot the data
    if "DATA" in hdf:
        data = hdf["DATA"]
        plot(data, mode="DATA")

    # -- plot the models (root MODEL or FITS/<id>/MODEL for multi-fit v2)
    models = _resolve_model_group(hdf, fit_id=fit_id)
    if models is not None:
        plot(models, mode="MODEL")

    enable_legend_toggle(fig, plot_theme)
    fig.toolbar.logo = None
    fig.yaxis.axis_label = y_label
    fig.xaxis.axis_label = x_label
    fig.yaxis.axis_label_text_font_size = "10pt"
    fig.xaxis.axis_label_text_font_size = "10pt"
    fig.min_border = 5

    hdf.close()

    return _finish_figure(fig, theme)


def plot_generic_large(datafile, *, theme=None, category=None, fit_id=None):
    """
    Generic plotting interface
    will plot the data and models as lines or circles/square.
    """
    hdf = h5py.File(datafile, "r")

    TOOLS = "pan, box_zoom, wheel_zoom, reset"

    xscale, yscale = _axis_types(hdf, category=category)

    x_label, y_label = resolve_axis_labels(hdf, category=category)

    fig = bpl.figure(
        width=800,
        height=500,
        sizing_mode='scale_width',
        toolbar_location="right",
        tools=TOOLS,
        x_axis_type=xscale,
        y_axis_type=yscale,
    )
    plot_theme = resolve_bokeh_theme(theme)
    source_colors: dict[str, str] = {}

    # -- plot the data
    if "DATA" in hdf:
        data = hdf["DATA"]

        for i, (name, dataset) in enumerate(_plotted_items(data)):
            if _is_photometry(dataset):
                _plot_photometry_by_source(
                    fig, name, dataset, colors=source_colors, plot_theme=plot_theme,
                    x_label=x_label, y_label=y_label,
                )
                continue
            color, line_dash = _series_style(name, i, 'DATA', plot_theme)
            xpar = get_attr(dataset, "xpar", "x")
            ypar = get_attr(dataset, "ypar", "y")
            legend = get_attr(dataset, 'label', None) or name

            # we might evenutally need this to convert bytes crap from hdf5 to string
            # datatable = astropy.io.misc.hdf5.read_table_hdf5(dataset, path=None, character_as_bytes=False)

            if get_attr(dataset, "datatype", None) == "continuous":
                fig.line(
                    dataset[xpar],
                    dataset[ypar],
                    color=color,
                    line_dash=line_dash,
                    legend_label=legend,
                )

            elif get_attr(dataset, "datatype", None) == "discrete":
                # Each discrete series needs its own source: Bokeh requires equal column lengths.
                bokehsource = bpl.ColumnDataSource({
                    name + "_x": dataset[xpar],
                    name + "_y": dataset[ypar],
                })
                if ypar + "_err" in dataset.dtype.names:
                    bokehsource.data[name + "_yerr"] = dataset[ypar + "_err"]

                rend = fig.scatter(
                    name + "_x",
                    name + "_y",
                    marker="circle",
                    color=color,
                    source=bokehsource,
                    size=7,
                    legend_label=legend,
                )

                tooltips = [(x_label, "@" + name + "_x")]
                if ypar + "_err" in dataset.dtype.names:
                    tooltips += [
                        (
                            y_label,
                            "@" + name + "_y +- @" + name + "_yerr",
                        )
                    ]

                    plot_errorbars(
                        fig,
                        dataset[xpar],
                        dataset[ypar],
                        dataset[ypar + "_err"],
                        line_width=1,
                        color=color,
                        legend_label=legend,
                    )
                else:
                    tooltips += [(y_label, "@" + name + "_y")]

                hover_tool = themed_field_hover_tool(
                    renderers=[rend],
                    tooltips=tooltips,
                    theme=plot_theme,
                )
                fig.add_tools(hover_tool)

    # -- plot the models (root MODEL or FITS/<id>/MODEL for multi-fit v2)
    models = _resolve_model_group(hdf, fit_id=fit_id)
    if models is not None:
        for i, (name, dataset) in enumerate(_plotted_items(models)):
            color, line_dash = _series_style(name, i, 'MODEL', plot_theme)
            xpar = get_attr(dataset, "xpar", "x")
            ypar = get_attr(dataset, "ypar", "y")

            legend = get_attr(dataset, 'label', None) or name
            if get_attr(dataset, "datatype", None) == "mask":
                _plot_fit_mask(fig, dataset, _fit_mask_bounds(hdf, models), legend)
            elif get_attr(dataset, "datatype", None) == "continuous":
                x, y = dataset[xpar], dataset[ypar]
                if name == 'continuum' and len(x) > CONTINUUM_PLOT_POINTS:
                    step = len(x) // CONTINUUM_PLOT_POINTS
                    x, y = x[::step], y[::step]
                line = fig.line(
                    x, y, color=color, line_dash=line_dash,
                    line_width=1.5 if name not in CONTEXT_SERIES_STYLES else 1.0, legend_label=legend,
                )
                line.visible = name not in CONTEXT_SERIES_STYLES
            elif get_attr(dataset, "datatype", None) == "discrete":
                fig.scatter(
                    dataset[xpar],
                    dataset[ypar],
                    marker="x",
                    color=color,
                    legend_label=legend,
                    size=10,
                )

    enable_legend_toggle(fig, plot_theme)
    fig.toolbar.logo = None
    fig.yaxis.axis_label = y_label
    fig.xaxis.axis_label = x_label
    fig.yaxis.axis_label_text_font_size = "10pt"
    fig.xaxis.axis_label_text_font_size = "10pt"
    fig.min_border = 5

    hdf.close()

    return _finish_figure(fig, theme)  # , button


def plot_generic_OC(datafile, *, theme=None, category=None, fit_id=None):
    hdf = h5py.File(datafile, "r")

    TOOLS = "pan, box_zoom, wheel_zoom, reset"

    oc_group = None
    if fit_id and "FITS" in hdf and fit_id in hdf["FITS"] and "O-C" in hdf["FITS"][fit_id]:
        oc_group = hdf["FITS"][fit_id]["O-C"]
    elif "O-C" in hdf:
        oc_group = hdf["O-C"]

    xscale = get_attr(oc_group, "xscale", default="linear") if oc_group is not None else "linear"
    yscale = get_attr(oc_group, "yscale", default="linear") if oc_group is not None else "linear"
    from analysis.categories import AnalysisCategory
    if category == AnalysisCategory.RV_CURVE:
        xscale, yscale = 'linear', 'linear'

    fig = bpl.figure(
        width=800,
        height=200,
        sizing_mode='scale_width',
        toolbar_location="right",
        tools=TOOLS,
        x_axis_type=xscale,
        y_axis_type=yscale,
    )
    colors = ["red", "blue", "green"]

    # -- plot the O-C

    if oc_group is not None:
        models = oc_group
        for i, (name, dataset) in enumerate(models.items()):
            color = colors[i % len(colors)]
            xpar = get_attr(dataset, "xpar", "x")
            ypar = get_attr(dataset, "ypar", "y")
            legend = get_attr(dataset, 'label', None) or name

            if get_attr(dataset, "datatype", None) == "continuous":
                fig.line(
                    dataset[xpar], dataset[ypar], color=color, legend_label=legend
                )
            elif get_attr(dataset, "datatype", None) == "discrete":
                fig.scatter(
                    dataset[xpar],
                    dataset[ypar],
                    marker="circle",
                    color=color,
                    legend_label=legend,
                    size=7,
                )

                if ypar + "_err" in dataset.dtype.names:
                    plot_errorbars(
                        fig,
                        dataset[xpar],
                        dataset[ypar],
                        dataset[ypar + "_err"],
                        line_width=1,
                        color=color,
                    )

        hline = mpl.Span(
            location=0,
            dimension="width",
            line_color=resolve_bokeh_theme(theme).outline,
            line_width=2,
            line_dash="dashed",
        )
        fig.add_layout(hline)

        oc_x, oc_y = resolve_axis_labels(hdf, category=category, prefer_group='O-C')
        fig.yaxis.axis_label = oc_y
        fig.xaxis.axis_label = oc_x

    else:
        plot_theme = resolve_bokeh_theme(theme)
        error_text = themed_status_label(
            x=400,
            y=100,
            x_units="screen",
            y_units="screen",
            text="No O-C data available.",
            theme=plot_theme,
        )

        fig.add_layout(error_text)

    fig.toolbar.logo = None
    fig.yaxis.axis_label_text_font_size = "10pt"
    fig.xaxis.axis_label_text_font_size = "10pt"
    fig.min_border = 5

    hdf.close()

    return _finish_figure(fig, theme)


def plot_generic_hist(datafile, *, theme=None):
    hdf = h5py.File(datafile, "r")

    figures = {}

    if "PARAMETERS" not in hdf:
        hdf.close()
        return figures

    data = hdf["PARAMETERS"]
    for _i, (name, dataset) in enumerate(data.items()):
        if "DISTRIBUTION" in dataset:
            err = dataset.attrs.get("err", 0.0)
            emin = dataset.attrs.get("emin", err)
            emax = dataset.attrs.get("emax", err)
            value = dataset.attrs.get("value", 0.0)

            title = f"{name} = {value:.2f} + {emax:.2f} - {emin:.2f}"

            fig = bpl.figure(
                width=280, height=280, sizing_mode='scale_width', tools=[], title=title,
            )

            xpar = get_attr(dataset, "xpar", "x")
            ypar = get_attr(dataset, "ypar", "y")

            x = dataset["DISTRIBUTION"][xpar]
            y = dataset["DISTRIBUTION"][ypar]
            width = np.average(x[1:] - x[0:-1])

            fig.vbar(x=x, width=width, bottom=0, top=y, color="black", fill_alpha=0)

            best = mpl.Span(
                location=value,
                dimension="height",
                line_color="red",
                line_width=2,
                line_dash="solid",
            )
            minv = mpl.Span(
                location=value - emin,
                dimension="height",
                line_color="red",
                line_width=2,
                line_dash="dashed",
            )
            maxv = mpl.Span(
                location=value + emin,
                dimension="height",
                line_color="red",
                line_width=2,
                line_dash="dashed",
            )
            fig.renderers.extend([best, minv, maxv])

            fig.min_border = 10
            fig.min_border_top = 1
            fig.min_border_bottom = 40
            fig.toolbar.logo = None
            fig.toolbar_location = None
            fig.title.align = "center"

            figures[name] = fig

    hdf.close()

    return _finish_figures(figures, theme)


def plot_generic_ci(datafile, *, theme=None):
    hdf = h5py.File(datafile, "r")

    figures = {}

    if "PARAMETERS" not in hdf:
        hdf.close()
        return figures

    data = hdf["PARAMETERS"]
    for _i, (name, dataset) in enumerate(data.items()):
        if "Chi2Val" in dataset:
            err = dataset.attrs.get("err", 0.0)
            emin = dataset.attrs.get("emin", err)
            emax = dataset.attrs.get("emax", err)
            value = dataset.attrs.get("value", 0.0)

            title = f"{name} = {value:.2f} + {emax:.2f} - {emin:.2f}"

            fig = bpl.figure(
                width=280, height=280, sizing_mode='scale_width', tools=[], title=title,
            )

            fig.ray(
                x=dataset["Chi2Val"]["x"],
                y=dataset["Chi2Val"]["y"],
                length=0,
                angle=np.pi / 2.0,
                line_width=3,
            )

            fig.line(
                dataset["Chi2Fit"]["x"],
                dataset["Chi2Fit"]["y"],
                line_width=1,
                color="red",
                alpha=0.7,
            )

            min_chi2 = np.min(dataset["Chi2Val"]["y"])
            fig.y_range = mpl.Range1d(0.85 * min_chi2, 1.25 * min_chi2)

            fig.min_border = 10
            fig.min_border_top = 1
            fig.min_border_bottom = 40
            fig.toolbar.logo = None
            fig.toolbar_location = None
            fig.title.align = "center"

            figures[name] = fig

    hdf.close()

    return _finish_figures(figures, theme)


# ============================================================================================
# Error plots (empty plot in case an exception is thrown
# ============================================================================================


def plot_error(width, height, *, theme=None):
    fig = bpl.figure(
        width=width, height=height, sizing_mode='scale_width', toolbar_location=None,
    )

    plot_theme = resolve_bokeh_theme(theme)
    error_text = themed_status_label(
        x=width / 2.0,
        y=height / 2.0,
        x_units="screen",
        y_units="screen",
        text="An error occured when trying to plot this dataset!",
        theme=plot_theme,
    )

    fig.add_layout(error_text)

    return _finish_figure(fig, theme)


def plot_error_large(*, theme=None):
    fig = bpl.figure(
        width=800, height=500, sizing_mode='scale_width', toolbar_location=None,
    )

    plot_theme = resolve_bokeh_theme(theme)
    error_text = themed_status_label(
        x=400,
        y=250,
        x_units="screen",
        y_units="screen",
        text="An error occured when trying to plot this dataset!",
        theme=plot_theme,
    )

    fig.add_layout(error_text)

    return _finish_figure(fig, theme)


# ASTRA's RV colours: primary points blue with a red model, secondary orange.
RV_PRIMARY_POINTS = '#0072B2'
RV_PRIMARY_MODEL = '#D55E00'
RV_SECONDARY = '#E69F00'
# Ring around RV points measured on a spectrum (click opens the spectrum).
RV_SPECTRUM_RING = '#009E73'


def _rv_orbit(data, fit_id, mtable):
    from analysis.auxil.rv_hdf5 import get_fit_parameters_dict
    from analysis.auxil.rv_model import rv_orbit_from_parameters

    if not fit_id:
        return None
    times = mtable['time'] if mtable is not None else np.array([])
    finite = times[np.isfinite(times)]
    reference_time = float(finite.min()) if finite.size else None
    return rv_orbit_from_parameters(
        get_fit_parameters_dict(data, fit_id), reference_time=reference_time,
    )


def _plot_rv_spectrum_links(fig, mtable, component, orbit, *, folded, point_link, plot_theme):
    """Ring the RV points measured on a spectrum; hover names it, a click opens it."""
    rows = [
        (i, point_link(float(t), int(c)))
        for i, (t, c) in enumerate(zip(mtable['time'], component, strict=True))
    ]
    rows = [(i, link) for i, link in rows if link]
    if not rows:
        return
    from analysis.auxil.rv_model import orbital_phase

    idx = np.array([i for i, _ in rows])
    x = np.asarray(mtable['time'], dtype=float)[idx]
    y = np.asarray(mtable['rv'], dtype=float)[idx]
    urls = [link[0] for _, link in rows]
    labels = [link[1] for _, link in rows]
    if folded:
        phase = orbital_phase(x, orbit)
        x = np.concatenate([phase - 1.0, phase])
        y = np.concatenate([y, y])
        urls, labels = urls * 2, labels * 2
    renderer = fig.scatter(
        'x', 'y', source=bpl.ColumnDataSource({'x': x, 'y': y, 'url': urls, 'spectrum': labels}),
        size=13, marker='circle', fill_alpha=0.0, line_width=2, color=RV_SPECTRUM_RING,
        legend_label='From spectrum',
    )
    fig.add_tools(mpl.TapTool(renderers=[renderer], callback=mpl.OpenURL(url='@url')))
    fig.add_tools(themed_field_hover_tool(
        renderers=[renderer],
        tooltips=[('spectrum', '@spectrum'), ('RV', '@y{0.00} km/s'), ('', 'click to open')],
        theme=plot_theme,
    ))


def plot_rv_curve(
    datafile, *, theme=None, fit_id=None, large=False, category=None, folded=False, point_link=None,
):
    """
    Plot RV measurements and the selected fit over time, or folded on its phase.

    ``point_link(time, component)`` returns (url, label) of the spectrum a
    point was measured on (ASTRA imports), or None.

    Fits without a stored MODEL get a Keplerian curve computed from their
    parameters. Returns None for ``folded`` when the fit has no usable orbit.
    """
    from analysis.auxil.fileio import read2dict
    from analysis.auxil.rv_hdf5 import (
        get_best_fit_id,
        get_measurements_table,
        is_rv_curve_v2,
        list_rv_fits,
        total_rv_error,
    )
    from analysis.auxil.rv_model import model_time_grid, orbital_phase, rv_at_phase, rv_model

    data = read2dict(datafile)
    if not is_rv_curve_v2(data):
        if folded:
            return None
        return plot_generic_large(datafile, theme=theme, category=category) if large else plot_generic(datafile, theme=theme, category=category)

    fit_id = fit_id or get_best_fit_id(data)
    mtable = get_measurements_table(data)
    orbit = _rv_orbit(data, fit_id, mtable)
    if folded and orbit is None:
        return None

    plot_theme = resolve_bokeh_theme(theme)
    fig_kwargs = dict(
        width=800 if large else 600,
        height=500 if large else 400,
        sizing_mode='scale_width',
        toolbar_location='right' if large else None,
    )
    if large:
        fig_kwargs['tools'] = 'pan, box_zoom, wheel_zoom, reset'
    fig = bpl.figure(**fig_kwargs)

    if mtable is not None:
        n = len(mtable['rv'])
        component = mtable.get('component')
        component = np.ones(n, dtype=int) if component is None else component
        flagged = mtable.get('flagged')
        flagged = np.zeros(n, dtype=bool) if flagged is None else flagged
        err = total_rv_error(mtable)
        sb2 = bool(np.any(component == 2))
        series = [
            ((component != 2) & ~flagged, 'Primary' if sb2 else 'Measurements', RV_PRIMARY_POINTS, 1.0),
            ((component == 2) & ~flagged, 'Secondary', RV_SECONDARY, 1.0),
            # Flagged points are excluded from fits (ASTRA); shown hollow.
            (flagged, 'Flagged', plot_theme.error_line, 0.0),
        ]
        for mask, label, color, fill_alpha in series:
            if not mask.any():
                continue
            x = mtable['time'][mask]
            y = mtable['rv'][mask]
            e = err[mask] if err is not None else None
            if folded:
                # Two cycles, phase -1 to 1, like ASTRA's folded view.
                phase = orbital_phase(x, orbit)
                x = np.concatenate([phase - 1.0, phase])
                y = np.concatenate([y, y])
                e = np.concatenate([e, e]) if e is not None else None
            fig.scatter(
                x, y, size=6, color=color, fill_alpha=fill_alpha, legend_label=label,
            )
            if e is not None and np.any(e > 0):
                plot_errorbars(fig, x, y, e, color=color, legend_label=label)
        if point_link is not None:
            _plot_rv_spectrum_links(
                fig, mtable, component, orbit, folded=folded, point_link=point_link, plot_theme=plot_theme,
            )

    fit_group = data.get('FITS', {}).get(fit_id, {}) if fit_id else {}
    stored_model = fit_group.get('MODEL') if isinstance(fit_group, dict) else None
    if not folded and isinstance(stored_model, dict) and stored_model:
        for i, (name, dataset) in enumerate(stored_model.items()):
            if hasattr(dataset, 'dtype') and getattr(dataset.dtype, 'names', None):
                names = dataset.dtype.names
                xpar = 'time' if 'time' in names else names[0]
                ypar = 'rv' if 'rv' in names else names[1]
                fig.line(
                    dataset[xpar], dataset[ypar],
                    color=MODEL_COLORS[i % len(MODEL_COLORS)],
                    legend_label=name,
                )
    elif orbit is not None:
        if folded:
            x = np.linspace(-1.0, 1.0, 801)
            curves = [(rv_at_phase(x, orbit, c), c) for c in (1, 2)]
        else:
            x = model_time_grid(mtable['time'] if mtable is not None else np.array([]), orbit)
            curves = [(rv_model(x, orbit, c), c) for c in (1, 2)]
        for y, c in curves:
            if c == 2 and orbit['k2'] is None:
                continue
            label = 'Model' if orbit['k2'] is None else f'Model {"primary" if c == 1 else "secondary"}'
            fig.line(
                x, y, line_width=2, legend_label=label,
                color=RV_PRIMARY_MODEL if c == 1 else RV_SECONDARY,
            )

    fits = list_rv_fits(data)
    if fit_id and fits:
        label = next((f['label'] for f in fits if f['id'] == fit_id), fit_id)
        fig.title.text = f'RV curve — {label}'

    enable_legend_toggle(fig, plot_theme)
    fig.xaxis.axis_label = 'Phase' if folded else 'Time (BJD)'
    fig.yaxis.axis_label = 'RV (km/s)'
    return _finish_figure(fig, theme)


def plot_analysis(datafile, category=None, *, theme=None, fit_id=None):
    """
    General plotting function for analysis
    """
    try:
        from analysis.categories import AnalysisCategory
        if category == AnalysisCategory.RV_CURVE:
            # Folded on the fit's orbit when it has one, else over time.
            folded = plot_rv_curve(
                datafile, theme=theme, fit_id=fit_id, large=False, category=category, folded=True,
            )
            return folded or plot_rv_curve(datafile, theme=theme, fit_id=fit_id, large=False, category=category)
        return plot_generic(datafile, theme=theme, category=category, fit_id=fit_id)
    except Exception as e:
        print(e)
        print(traceback.format_exc())
        return plot_error(600, 400, theme=theme)


def plot_analysis_large(datafile, category=None, *, theme=None, fit_id=None, point_link=None):
    """
    General plotting function for analysis, makes the large version plot for
    the detail pages including extra info when hovering over a figure
    """
    try:
        from analysis.categories import AnalysisCategory
        if category == AnalysisCategory.RV_CURVE:
            return plot_rv_curve(
                datafile, theme=theme, fit_id=fit_id, large=True, category=category, point_link=point_link,
            )
        return plot_generic_large(datafile, theme=theme, category=category, fit_id=fit_id)
    except Exception as e:
        print(e)
        print(traceback.format_exc())
        return plot_error_large(theme=theme)


def plot_analysis_oc(datafile, category=None, *, theme=None, fit_id=None):
    try:
        return plot_generic_OC(datafile, theme=theme, category=category, fit_id=fit_id)
    except Exception as e:
        print(e)
        print(traceback.format_exc())
        return plot_error(800, 200, theme=theme)


def plot_parameter_ci(datafile, category=None, *, theme=None):
    """
    General plotting function for the confidence intervals of the parameters.
    This will return a figure for each confidence interval (1D) that is included
    in the datafile
    """

    try:
        return plot_generic_ci(datafile, theme=theme)
    except Exception as e:
        print(e)
        print(traceback.format_exc())
        return plot_error(280, 280, theme=theme)
