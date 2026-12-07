import logging

from analysis.auxil import plot_analyses
from analysis.categories import AnalysisCategory

logger = logging.getLogger(__name__)


def rv_point_link(analysis):
    """
    (time, component) -> (url, label) of the spectrum an RV point was measured
    on, for ASTRA imports; None when no point has one.
    """
    if analysis.category != AnalysisCategory.RV_CURVE:
        return None
    try:
        from interop.originals import rv_point_key, rv_point_spectra
    except ImportError:
        return None
    spectra = rv_point_spectra(analysis)
    if not spectra:
        return None
    from AOTS.page_urls import spectrum_detail_url
    from observations.models import Spectrum

    slug = analysis.project.slug
    info = {
        spec.pk: (spectrum_detail_url(slug, spec.pk), f'{spec.instrument} · HJD {spec.hjd:.4f}')
        for spec in Spectrum.objects.filter(pk__in=set(spectra.values()))
    }

    def link(time, component):
        return info.get(spectra.get(rv_point_key(time, component)))

    return link


def plot_analysis_figure(analysis, *, theme=None, fit_id=None):
    return plot_analyses.plot_analysis(
        analysis.datafile.path, analysis.category, theme=theme, fit_id=fit_id,
    )


def plot_analysis_large(analysis, *, theme=None, fit_id=None):
    return plot_analyses.plot_analysis_large(
        analysis.datafile.path, analysis.category, theme=theme, fit_id=fit_id,
        point_link=rv_point_link(analysis),
    )


def plot_analysis_oc(analysis, *, theme=None, fit_id=None):
    return plot_analyses.plot_analysis_oc(
        analysis.datafile.path, analysis.category, theme=theme, fit_id=fit_id,
    )


def plot_parameter_histograms(analysis, *, theme=None):
    return plot_analyses.plot_generic_hist(analysis.datafile.path, theme=theme)


def plot_parameter_ci(analysis, *, theme=None):
    return plot_analyses.plot_parameter_ci(analysis.datafile.path, analysis.category, theme=theme)


def plot_rv_phase(analysis, *, theme=None, fit_id=None):
    """RV curve folded on the fit's orbit, or None without a complete orbit."""
    try:
        return plot_analyses.plot_rv_curve(
            analysis.datafile.path, theme=theme, fit_id=fit_id, large=True,
            category=analysis.category, folded=True, point_link=rv_point_link(analysis),
        )
    except Exception:
        logger.exception('Phase plot failed for analysis %s', analysis.pk)
        return None


def plot_analysis_detail_figures(analysis, *, theme=None, fit_id=None):
    """Fit, O-C, and histogram figures for analysis detail views."""
    fit = plot_analysis_large(analysis, theme=theme, fit_id=fit_id)
    oc = plot_analysis_oc(analysis, theme=theme, fit_id=fit_id)
    hist = plot_parameter_histograms(analysis, theme=theme)
    figures = dict(hist, **{'fit': fit, 'oc': oc})
    if analysis.category == AnalysisCategory.RV_CURVE:
        phase = plot_rv_phase(analysis, theme=theme, fit_id=fit_id)
        if phase is not None:
            figures['fit_phase'] = phase
    return figures
