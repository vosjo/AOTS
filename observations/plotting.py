"""
collection of all necessary bokeh plotting functions for spectra
"""
import astropy.units as u
import numpy as np
import pandas as pd
from astropy.coordinates import AltAz, SkyCoord, get_body
from astropy.time import Time
from bokeh import models as mpl
from bokeh import plotting as bpl
from bokeh.models import Range1d, TabPanel, Tabs
from specutils import Spectrum as SpecutilsSpectrum

from dash.bokeh_theme import (
    add_centered_plot_notice,
    apply_bokeh_figure_theme,
    apply_bokeh_tabs_theme,
    resolve_bokeh_theme,
    themed_field_hover_tool,
)
from observations.auxil import tools as spectools
from observations.services import fits_io
from stars.models import Star
from stars.photometry_bands import SURVEY_PLOT_COLORS
from stars.photometry_bands import ZEROPOINTS as zeropoints

from .models import LightCurve, Spectrum


def plot_visibility(observation, *, theme=None):
    """
    Plot airmass and moondistance on the night of observations
    """
    plot_theme = resolve_bokeh_theme(theme)

    fig = bpl.figure(
        height=300,
        sizing_mode='scale_width',
        toolbar_location=None,
        y_range=(0, 90),
    )

    fig.toolbar.logo = None
    fig.title.align = 'center'
    fig.yaxis.axis_label = 'Altitude (dgr)'
    fig.xaxis.axis_label = 'Hours from sunset'
    fig.yaxis.axis_label_text_font_size = '10pt'
    fig.xaxis.axis_label_text_font_size = '10pt'
    fig.min_border = 10
    fig.x_range = Range1d(0, 24)

    try:

        if observation.observatory.space_craft:
            add_centered_plot_notice(
                fig,
                theme=plot_theme,
                title='Space-based observatory',
                detail='The visibility plot does not apply.',
                kind='info',
            )

            apply_bokeh_figure_theme(fig, plot_theme)
            return fig

        observatory = observation.observatory.get_EarthLocation()

        time = Time(observation.hjd, format='jd')

        sunset, sunrise = observation.observatory.get_sunset_sunrise(time)
        sunset_jd = sunset.jd

        times = Time(np.linspace(sunset_jd, sunrise.jd, 100), format='jd')

        star = SkyCoord(ra=observation.ra * u.deg, dec=observation.dec * u.deg, )

        frame_star = AltAz(obstime=times, location=observatory)

        star_altaz = star.transform_to(frame_star)

        moon = get_body('moon', times)
        moon_altaz = moon.transform_to(frame_star)

        hours = (times.jd - sunset_jd) * 24.0
        star_alt = np.asarray(star_altaz.alt.to(u.deg))
        moon_alt = np.asarray(moon_altaz.alt.to(u.deg))

        fig.line(hours, star_alt, color=plot_theme.marker_fill, line_width=2)
        fig.line(hours, moon_alt, color='orange', line_dash='dashed', line_width=2)

        obs_half_jd = observation.exptime / 2.0 / 86400.0
        obs_left = (time.jd - obs_half_jd - sunset_jd) * 24.0
        obs_right = (time.jd + obs_half_jd - sunset_jd) * 24.0
        obs = mpl.BoxAnnotation(left=obs_left, right=obs_right, fill_alpha=0.5, fill_color='red')
        fig.add_layout(obs)

    except Exception as e:

        print(e)

        add_centered_plot_notice(
            fig,
            theme=plot_theme,
            title='Visibility plot unavailable',
            detail='Could not compute altitude curves.',
            kind='warning',
        )

    apply_bokeh_figure_theme(fig, plot_theme)
    return fig


def _prepare_spectrum(spectrum, specfile, *, rebin=1, normalize=True, porder=3):
    """
    One spectrum file ready to plot: barycentric shift, rebinning, normalization
    (echelle orders merged). Returns (wave, flux, flux unit label, rel_wave,
    rel_err); the relative errors (1-D spectra with an error column) are None
    otherwise.
    """
    instrument = spectrum.instrument
    funit_str = spectrum.flux_units
    if funit_str == 'ADU':
        funit = u.adu
    elif funit_str == 'ergs/cm/cm/s/A':
        funit = u.erg / u.cm / u.cm / u.s / u.AA
    else:
        funit = u.ct
    rel_wave = None

    #   Extract data
    wave, flux, header = specfile.get_spectrum()

    #   Relative 1-sigma errors (simple 1-D spectra): unchanged by the
    #   barycentric shift and the normalization, so they follow the flux.
    rel_err = None
    if len(wave) and not isinstance(wave[0], np.ndarray):
        errors = fits_io.read_specfile_errors(specfile, len(flux))
        if errors is not None:
            flux_arr = np.asarray(flux, dtype=float)
            with np.errstate(divide='ignore', invalid='ignore'):
                rel_err = np.where(flux_arr != 0, np.abs(errors / flux_arr), np.nan)

    #   Barycentric correction
    if not spectrum.barycor_bool:
        #   Set value for barycenter correction
        barycor = spectrum.barycor
        #   Apply barycenter correction
        wave = spectools.doppler_shift(wave, barycor)

    #   Instrument specific settings
    if instrument == 'HERMES' or instrument == 'FEROS':
        #   Restrict wavelength range
        sel = np.where(wave > 3860)
        wave, flux = wave[sel], flux[sel]
        if rel_err is not None:
            rel_err = rel_err[sel]

    #   Errors of averaged bins shrink by sqrt(n) (independent pixels)
    if rel_err is not None:
        rel_wave, rel_err = spectools.rebin_spectrum(wave, rel_err, binsize=rebin, mean=True)
        rel_err = np.asarray(rel_err, dtype=float) / np.sqrt(max(int(rebin or 1), 1))
        rel_wave = np.asarray(rel_wave, dtype=float)

    #   Rebin spectrum
    #   If the spectrum is already normalized, set 'mean' to True to keep
    #   the continuum at ~1.
    if spectrum.normalized:
        wave, flux = spectools.rebin_spectrum(
            wave,
            flux,
            binsize=rebin,
            mean=True,
        )
    else:
        wave, flux = spectools.rebin_spectrum(wave, flux, binsize=rebin)

    ###
    #   Normalize & merge spectra

    #   Identify echelle spectra
    #   -> wave is a np.ndarray of np.ndarrays
    if isinstance(wave[0], np.ndarray):
        #   Set normalize to true if current value is 'None'
        if normalize is None:
            normalize = True

        #   Normalize & merge spectra
        if normalize:
            #   Prepare list for echelle orders
            orders = []

            #   Loop over each order
            for i, w in enumerate(wave):
                #   Create Spectrum objects
                orders.append(
                    SpecutilsSpectrum(
                        spectral_axis=w * u.AA,
                        flux=flux[i] * funit,
                    )
                )

            #   Normalize & merge spectra
            wave, flux = spectools.norm_merge_spectra(orders, order=porder)
            wave = wave.value

            #   Set flux unit to 'normalized'
            funit_str = 'normalized'
        else:
            #   Merge spectra
            wave, flux = spectools.merge_spectra(wave, flux)
    else:
        #   Normalize & merge spectra
        if normalize:
            #   Create Spectrum object
            spec = SpecutilsSpectrum(spectral_axis=wave * u.AA, flux=flux * funit)

            #   Normalize spectrum
            spec, std = spectools.norm_spectrum(spec, order=porder)

            #   Split spectrum in 10 segments,
            #   if standard deviation is too high
            if std > 0.05:
                nsegment = 10
                nwave = len(wave)
                step = int(nwave / nsegment)
                segments = []

                #   Loop over segments
                i_old = 0
                for i in range(step, step * nsegment, step):
                    #   Cut segments and add overlay range to the
                    #   segments, so that the normalization afterburner
                    #   can take effect
                    overlap = int(step * 0.15)
                    if i == step:
                        flux_seg = flux[i_old:i + overlap]
                        wave_seg = wave[i_old:i + overlap]
                    elif i == nsegment - 1:
                        flux_seg = flux[i_old - overlap:]
                        wave_seg = wave[i_old - overlap:]
                    else:
                        flux_seg = flux[i_old - overlap:i + overlap]
                        wave_seg = wave[i_old - overlap:i + overlap]
                    i_old = i

                    #   Create Spectrum objects for the segments
                    segments.append(
                        SpecutilsSpectrum(
                            spectral_axis=wave_seg * u.AA,
                            flux=flux_seg * funit,
                        )
                    )
                #   Normalize & merge spectra
                wave, flux = spectools.norm_merge_spectra(
                    segments,
                    order=porder,
                )
                wave = wave.value

            else:
                wave = np.asarray(spec.spectral_axis)
                flux = np.asarray(spec.flux)

            #   Set flux unit to 'normalized'
            funit_str = 'normalized'

    return wave, flux, funit_str, rel_wave, rel_err


def _annotate_lines(fig, wave, plot_theme):
    """Mark the H and He lines inside the plotted wavelength range."""
    Lines = [
        (3204.11, 'darkblue', 'HeII'),
        (3835.39, 'red', 'Hη'),
        (3888.05, 'red', 'Hζ'),
        (3970.07, 'red', 'Hε'),
        (4103., 'red', 'Hδ'),
        (4201., 'darkblue', 'HeII'),
        (4340.49, 'red', 'Hγ'),
        # (4339, 'darkblue', 'HeII'),
        (4471, 'blue', 'HeI'),
        (4542, 'darkblue', 'HeII'),
        (4687, 'darkblue', 'HeII'),
        (4861.36, 'red', 'Hβ'),
        (4922, 'blue', 'HeI'),
        (5412., 'darkblue', 'HeII'),
        (5877, 'blue', 'HeI'),
        (6562.1, 'red', 'Hα'),
        (6685, 'darkblue', 'HeII'),
    ]
    Annot = []

    #   For each line make an annotation box and and a label
    for h in Lines:
        #   Restrict to lines in plot range
        if h[0] > wave[0] and h[0] < wave[-1]:
            #   Make annotation
            Annot.append(
                mpl.BoxAnnotation(
                    left=h[0] - 2,
                    right=h[0] + 2,
                    fill_alpha=0.3,
                    fill_color=h[1]
                )
            )
            #   Make label
            lab = mpl.Label(
                x=h[0],
                y=345.,
                y_units='screen',
                text=h[2],
                angle=90,
                angle_units='deg',
                text_align='right',
                text_color=h[1],
                text_alpha=0.6,
                text_font_size='14px',
                border_line_color=plot_theme.outline,
                border_line_alpha=1.0,
                background_fill_color=plot_theme.plot_border,
                background_fill_alpha=0.3,
            )
            fig.add_layout(lab)
    #   Render annotations
    fig.renderers.extend(Annot)


# All spectra of a star in one plot: points per spectrum (longer ones are
# averaged down) and the colour scale (by observation time).
STAR_SPECTRA_POINTS_MAX = 15_000
STAR_SPECTRUM_HIGHLIGHT = '#D55E00'   # the page's spectrum; not in the Viridis scale


def _bin_down(wave, flux, max_points):
    """Average a long spectrum down to about ``max_points`` points."""
    wave, flux = np.asarray(wave, dtype=float), np.asarray(flux, dtype=float)
    if wave.size <= max_points:
        return wave, flux
    n = int(np.ceil(wave.size / max_points))
    m = wave.size // n * n
    return wave[:m].reshape(-1, n).mean(axis=1), flux[:m].reshape(-1, n).mean(axis=1)


def _spectrum_label(spectrum):
    from observations.api.formatting import hjd2date

    date = hjd2date(spectrum.hjd) if spectrum.hjd else ''
    coadd = ' (co-add)' if spectrum.master else ''
    return f'{spectrum.instrument or "Spectrum"} {date}{coadd}'.strip()


def plot_star_spectra(spectrum, *, rebin=1, normalize=True, porder=3, theme=None):
    """
    All spectra of the spectrum's star (same project) in one plot, coloured by
    observation time, the page's spectrum highlighted. Without normalization
    each spectrum is divided by its median flux, so different units compare.
    """
    from bokeh.palettes import Viridis256

    from analysis.auxil.plot_analyses import enable_legend_toggle

    plot_theme = resolve_bokeh_theme(theme)
    if spectrum.star_id is None:
        spectra = [spectrum]
    else:
        spectra = list(
            Spectrum.objects.filter(star_id=spectrum.star_id, project_id=spectrum.project_id).order_by('hjd', 'pk')
        )
    curves = []
    for spec in spectra:
        specfile = spec.specfile_set.order_by('filetype').first()
        if specfile is None:
            continue
        try:
            wave, flux, funit_str, _rel_wave, _rel_err = _prepare_spectrum(
                spec, specfile, rebin=rebin, normalize=normalize, porder=porder,
            )
        except Exception:
            continue   # an unreadable file does not stop the other spectra
        wave, flux = _bin_down(wave, flux, STAR_SPECTRA_POINTS_MAX)
        if funit_str != 'normalized':
            median = np.nanmedian(flux)
            if np.isfinite(median) and median != 0:
                flux = flux / median
        curves.append((spec, wave, flux))

    fig = bpl.figure(height=320, sizing_mode='scale_width')
    all_flux = np.concatenate([flux for _s, _w, flux in curves]) if curves else np.array([1.0])
    finite = all_flux[np.isfinite(all_flux)]
    if finite.size:
        lo, hi = np.percentile(finite, [0.5, 99.5])
        pad = 0.1 * (hi - lo or 1.0)
        fig.y_range = Range1d(max(lo - pad, 0.0), hi + pad)
    n = len(curves)
    for i, (spec, wave, flux) in enumerate(curves):
        current = spec.pk == spectrum.pk
        color = STAR_SPECTRUM_HIGHLIGHT if current else Viridis256[int(round(i * 255 / max(n - 1, 1)))]
        label = _spectrum_label(spec) + (' (this spectrum)' if current else '')
        fig.line(wave, flux, line_width=1.6 if current else 1.0, color=color, alpha=1.0 if current else 0.8,
                 legend_label=label)
    if curves:
        waves = np.concatenate([w for _s, w, _f in curves])
        _annotate_lines(fig, np.array([np.nanmin(waves), np.nanmax(waves)]), plot_theme)
        fig.legend.location = 'bottom_right'
        enable_legend_toggle(fig, plot_theme)
    fig.toolbar.logo = None
    fig.yaxis.axis_label = 'Flux (normalized)' if normalize else 'Relative flux (÷ median)'
    fig.xaxis.axis_label = 'Wavelength (AA)'
    fig.min_border = 5
    apply_bokeh_figure_theme(fig, plot_theme)

    tabs_widget = Tabs(tabs=[TabPanel(child=fig, title=f'All {n} spectra')], sizing_mode='scale_width')
    apply_bokeh_tabs_theme(tabs_widget, plot_theme, mode='light' if theme == 'light' else 'dark')
    return tabs_widget


def plot_spectrum(spectrum_id, rebin=1, normalize=True, porder=3, project=None, *, theme=None,
                  all_spectra=False):
    '''
    Plot spectrum (one tab per spectrum file), or with ``all_spectra`` all
    spectra of its star in one plot (plot_star_spectra).

    Parameters:
    -----------
    spectrum_id
        ID of the spectrum
    rebin               int()
        Bin size
    normalize           bool()
        Normalize spectrum yes/no

    Returns:
    --------
    tabs

    '''

    plot_theme = resolve_bokeh_theme(theme)

    #   Load spectrum, individual spectra (specfiles), and instrument
    spectrum = Spectrum.objects.select_related('project').get(pk=spectrum_id)
    from AOTS.project_scoping import assert_plot_belongs_to_project
    assert_plot_belongs_to_project(spectrum, project)
    if all_spectra:
        return plot_star_spectra(spectrum, rebin=rebin, normalize=normalize, porder=porder, theme=theme)
    specfiles = spectrum.specfile_set.order_by('filetype')

    #   Prepare list for tabs in the figure
    tabs = []

    #   Loop over spectra
    for specfile in specfiles:
        wave, flux, funit_str, rel_wave, rel_err = _prepare_spectrum(
            spectrum, specfile, rebin=rebin, normalize=normalize, porder=porder,
        )

        #   Set the maximum and minimum so that weird peaks
        #   are cut off automatically.
        fsort = np.sort(flux)[::-1]
        maxf = fsort[int(np.floor(len(flux) / 100.))] * 1.2
        minf = np.max([np.min(flux) * 0.95, 0])

        #   Initialize figure
        fig = bpl.figure(
            height=250,
            sizing_mode='scale_width',
            y_range=[minf, maxf],
        )

        #   Error band (±1 sigma) below the spectrum, toggled in the legend
        if rel_err is not None and len(rel_wave) > 1:
            band = np.interp(wave, rel_wave, rel_err, left=np.nan, right=np.nan)
            band = np.where(np.isfinite(band), band, 0.0)
            fig.varea(
                x=wave, y1=flux * (1 - band), y2=flux * (1 + band),
                fill_color=plot_theme.marker_fill, fill_alpha=0.25, legend_label='±1σ error',
            )

        #   Plot spectrum
        fig.line(
            wave, flux, line_width=1, color=plot_theme.marker_fill,
            **({'legend_label': 'Spectrum'} if rel_err is not None else {}),
        )

        _annotate_lines(fig, wave, plot_theme)

        if fig.legend:
            from analysis.auxil.plot_analyses import enable_legend_toggle

            fig.legend.location = 'bottom_right'
            enable_legend_toggle(fig, plot_theme)

        #   Set figure labels
        fig.toolbar.logo = None
        fig.yaxis.axis_label = 'Flux (' + funit_str + ')'
        fig.xaxis.axis_label = 'Wavelength (AA)'
        fig.yaxis.axis_label_text_font_size = '10pt'
        fig.xaxis.axis_label_text_font_size = '10pt'
        fig.min_border = 5

        apply_bokeh_figure_theme(fig, plot_theme)

        #   Fill tabs list
        tabs.append(TabPanel(child=fig, title=specfile.filetype))

    #   Make figure from tabs list
    tabs_widget = Tabs(tabs=tabs, sizing_mode='scale_width')
    apply_bokeh_tabs_theme(
        tabs_widget,
        plot_theme,
        mode='light' if theme == 'light' else 'dark',
    )
    return tabs_widget


def consensus_orbital_period_days(star) -> float | None:
    """Orbital period P from star consensus parameters, in days (light-curve time axis)."""
    if star is None:
        return None
    from analysis.services.parameter_consensus import get_consensus_parameter

    param = get_consensus_parameter(star, 'p', component=0)
    if param is None or not param.valid:
        return None
    try:
        value = float(param.value)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None

    unit = (param.unit or 'd').strip().lower()
    if unit in ('h', 'hr', 'hour', 'hours'):
        return value / 24.0
    return value


def default_phase_period_days_for_star(star) -> float | None:
    return consensus_orbital_period_days(star)


# Auto style: points up to this many measurements, a line above. Sparse
# surveys (ATLAS, ZTF) need points, dense curves (TESS) read better as lines.
LC_POINTS_MAX = 2000
LC_STYLES = ('auto', 'points', 'lines')
# Okabe–Ito colours for several curves in one plot.
LC_COLORS = ('#0072B2', '#D55E00', '#009E73', '#E69F00', '#CC79A7', '#56B4E9')


def _lc_style(style, n_points):
    if style in ('points', 'lines'):
        return style
    return 'points' if n_points <= LC_POINTS_MAX else 'lines'


def _draw_lc(fig, x, y, *, style, color, legend=None):
    kwargs = {'legend_label': legend} if legend else {}
    if style == 'points':
        fig.scatter(x, y, size=4, color=color, **kwargs)
    else:
        fig.line(x, y, line_width=1, color=color, **kwargs)


def _draw_lc_flagged(fig, x, y, *, color, legend):
    """User-flagged points (excluded from fits in ASTRA): hollow, never joined."""
    fig.scatter(x, y, size=4, color=color, fill_alpha=0.0, line_alpha=0.6, legend_label=legend)


def _lc_label(lightcurve):
    instrument, passband = lightcurve.instrument or '', lightcurve.passband or ''
    if passband in ('', 'UK') or passband in instrument:
        return instrument or passband or f'Light curve {lightcurve.pk}'
    return f'{instrument} {passband}'.strip()


def star_lightcurves(lightcurve):
    """All light curves of the star (same project), this one first."""
    if lightcurve.star_id is None:
        return [lightcurve]
    others = LightCurve.objects.filter(star_id=lightcurve.star_id, project_id=lightcurve.project_id)
    return [lightcurve, *others.exclude(pk=lightcurve.pk).order_by('instrument', 'passband', 'pk')]


def plot_lightcurve(lightcurve_id, period=None, binsize=0.01, project=None, *, theme=None,
                    style='auto', all_curves=False, quantity='flux'):
    """
    Time and phase plots of a light curve, or of all light curves of its star.

    ``style`` is 'points', 'lines' or 'auto' (by number of points, per curve).
    Several curves share one time axis (BJD − 2457000) and are divided by their
    median flux so different surveys and units compare. ``quantity='mag'``
    plots magnitudes (inverted axis; several curves as offsets from their
    median), for curves that have them.
    """
    magnitudes = quantity == 'mag'
    from analysis.auxil.plot_analyses import enable_legend_toggle
    from interop.lc_time import TESS_BTJD_ORIGIN, native_time_to_bjd

    plot_theme = resolve_bokeh_theme(theme)
    lightcurve = LightCurve.objects.select_related('project', 'star').get(pk=lightcurve_id)
    from AOTS.project_scoping import assert_plot_belongs_to_project
    assert_plot_belongs_to_project(lightcurve, project)

    curves = star_lightcurves(lightcurve) if all_curves else [lightcurve]
    combined = len(curves) > 1
    series = []
    for i, lc in enumerate(curves):
        time, flux, _header = lc.get_lightcurve()
        time = np.asarray(time, dtype=float)
        flux = np.asarray(flux, dtype=float)
        if magnitudes:
            mags = fits_io.read_lightcurve_magnitudes(lc, flux.size)
            if mags is None:
                continue   # a curve without magnitudes is left out of the magnitude plot
            flux = mags[0]
        flagged = fits_io.read_lightcurve_flags(lc, flux.size)
        if flagged is None:
            flagged = np.zeros(flux.size, dtype=bool)
        if combined:
            time = native_time_to_bjd(
                time, telescope=lc.telescope or '', instrument=lc.instrument or '',
                fits_path=lc.lcfile.path,
            ) - TESS_BTJD_ORIGIN
            median = np.nanmedian(flux[~flagged]) if (~flagged).any() else np.nanmedian(flux)
            if magnitudes and np.isfinite(median):
                flux = flux - median
            elif np.isfinite(median) and median != 0:
                flux = flux / median
        color = LC_COLORS[i % len(LC_COLORS)] if combined else plot_theme.marker_fill
        legend = _lc_label(lc) if combined else ('Light curve' if flagged.any() else None)
        series.append((time, flux, color, legend, flagged))

    fig1 = bpl.figure(width=1600, height=400, sizing_mode='scale_width')
    for time, flux, color, legend, flagged in series:
        used = ~flagged
        _draw_lc(fig1, time[used], flux[used], style=_lc_style(style, int(used.sum())), color=color, legend=legend)
        if flagged.any():
            _draw_lc_flagged(fig1, time[flagged], flux[flagged], color=color, legend=f'{legend} flagged')

    fig1.toolbar.logo = None
    if magnitudes:
        fig1.yaxis.axis_label = 'Δ magnitude (− median)' if combined else 'Magnitude'
        fig1.y_range.flipped = True   # brighter up
    else:
        fig1.yaxis.axis_label = 'Relative flux (÷ median)' if combined else 'Flux'
    fig1.xaxis.axis_label = 'BJD − 2457000' if combined else 'Time (TJD)'
    fig1.yaxis.axis_label_text_font_size = '10pt'
    fig1.xaxis.axis_label_text_font_size = '10pt'
    fig1.min_border = 5

    fig2 = bpl.figure(width=1600, height=400, sizing_mode='scale_width')
    fig2.x_range = Range1d(0, 1)

    phase_period = period

    if phase_period is not None:
        for time, flux_all, color, legend, flagged in series:
            used = ~flagged
            # calculate phase and sort on phase
            phase = time[used] % phase_period / phase_period
            inds = phase.argsort()
            phase, flux = phase[inds], flux_all[used][inds]

            # rebin the phase light curve
            phase, flux = spectools.rebin_phased_lightcurve(phase, flux, binsize=binsize)

            phase = np.hstack([phase, phase + 1])
            flux = np.hstack([flux, flux])

            # Same style as the time plot: decided by the measurements, not the bins.
            _draw_lc(fig2, phase, flux, style=_lc_style(style, int(used.sum())), color=color, legend=legend)
            if flagged.any():
                flagged_phase = time[flagged] % phase_period / phase_period
                _draw_lc_flagged(
                    fig2, np.hstack([flagged_phase, flagged_phase + 1]),
                    np.hstack([flux_all[flagged], flux_all[flagged]]), color=color, legend=f'{legend} flagged',
                )

    else:
        all_flux = np.concatenate([flux for _t, flux, _c, _l, _f in series]) if series else np.array([])
        if all_flux.size:
            flux_min = float(np.nanmin(all_flux))
            flux_max = float(np.nanmax(all_flux))
            if np.isfinite(flux_min) and np.isfinite(flux_max) and flux_min != flux_max:
                pad = 0.05 * (flux_max - flux_min)
                fig2.y_range = Range1d(flux_min - pad, flux_max + pad)
                if magnitudes:
                    fig2.y_range = Range1d(flux_max + pad, flux_min - pad)
            elif np.isfinite(flux_min):
                fig2.y_range = Range1d(flux_min - 1.0, flux_min + 1.0)

        add_centered_plot_notice(
            fig2,
            theme=plot_theme,
            title='No period set',
            detail='Set a period to show the folded light curve.',
            kind='info',
        )

    fig2.toolbar.logo = None
    fig2.yaxis.axis_label = fig1.yaxis.axis_label
    if magnitudes and phase_period is not None:
        fig2.y_range.flipped = True
    fig2.xaxis.axis_label = 'Phase'
    fig2.yaxis.axis_label_text_font_size = '10pt'
    fig2.xaxis.axis_label_text_font_size = '10pt'
    fig2.min_border = 5

    enable_legend_toggle(fig1, plot_theme)
    enable_legend_toggle(fig2, plot_theme)
    apply_bokeh_figure_theme(fig1, plot_theme)
    apply_bokeh_figure_theme(fig2, plot_theme)

    return fig1, fig2


def plot_sed(star_id, project=None, *, theme=None):
    plot_theme = resolve_bokeh_theme(theme)

    star = Star.objects.select_related('project').get(pk=star_id)
    from AOTS.project_scoping import assert_plot_belongs_to_project
    assert_plot_belongs_to_project(star, project)
    photometry = star.photometry_set.all()

    data = []

    for p in photometry:

        if p.band not in zeropoints:
            continue

        zp = zeropoints[p.band]
        system = p.band.split('.')[0]

        flux = zp * 10 ** (-p.measurement / 2.5)

        data.append(dict(
            wave=p.wavelength,
            flux=flux,
            band=p.band,
            mag=p.measurement,
            err=p.error,
            system=system
        ))

    photd = pd.DataFrame(data)

    source = bpl.ColumnDataSource(photd)

    tools = [
        mpl.PanTool(),
        mpl.WheelZoomTool(),
        mpl.BoxZoomTool(),
        mpl.ResetTool()
    ]

    fig = bpl.figure(
        width=600,
        height=400,
        x_axis_type="log",
        y_axis_type="log",
        tools=tools
    )

    fig.toolbar.logo = None

    fig.yaxis.axis_label = "Flux"
    fig.xaxis.axis_label = "Wavelength (AA)"

    fig.yaxis.axis_label_text_font_size = "10pt"
    fig.xaxis.axis_label_text_font_size = "10pt"

    fig.min_border = 5

    if not data:
        fig.text(
            x=[0.5],
            y=[0.5],
            text=["No photometry available"],
            text_align="center",
            text_color=plot_theme.tick_text,
        )
        apply_bokeh_figure_theme(fig, plot_theme)
        return fig

    # invisible hover layer
    main_plot = fig.scatter(
        'wave',
        'flux',
        size=8,
        marker="circle",
        color='white',
        alpha=0.1,
        source=source,
        name="hover"
    )

    colors = SURVEY_PLOT_COLORS

    # plot per system
    for system, group in photd.groupby("system"):

        fig.scatter(
            group.wave,
            group.flux,
            marker="circle",
            size=9,
            color=colors.get(system, "black"),
            fill_alpha=0.3,
            line_alpha=1.0,
            line_width=1.5
        )

    hover = themed_field_hover_tool(
        renderers=[main_plot],
        tooltips=[
            ("band", "@band"),
            ("magnitude", "@mag ± @err"),
        ],
        theme=plot_theme,
    )

    fig.add_tools(hover)

    apply_bokeh_figure_theme(fig, plot_theme)

    return fig
