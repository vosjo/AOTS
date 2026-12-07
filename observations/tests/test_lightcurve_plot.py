import tempfile

import numpy as np
from bokeh.models import GlyphRenderer
from django.test import TestCase, override_settings

from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.import_service import import_astra_package
from observations.models import LightCurve
from observations.plotting import LC_POINTS_MAX, plot_lightcurve
from stars.models import Project


def _glyphs(fig):
    return [type(r.glyph).__name__ for r in fig.renderers if isinstance(r, GlyphRenderer)]


def _curve(bp: BlobPool, n: int, start: float, level: float) -> dict:
    bjd = start + np.arange(n) * 0.01
    return {
        'n': n,
        'b_bjd': bp.add_doubles(list(bjd)),
        'b_flux': bp.add_doubles(list(level + 0.01 * np.sin(bjd))),
        'b_ferr': bp.add_doubles([0.001] * n),
        'filters': ['G'],
    }


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class LightcurvePlotTests(TestCase):
    def setUp(self):
        bp = BlobPool()
        star = {
            'id': 'lc-star', 'alias': 'LC Star', 'ra': 30.0, 'dec': 42.0, 'spectra': [],
            'photometry': {'lightcurves': {
                'SPARSE': _curve(bp, 50, 2459000.0, 20.0),
                'DENSE': _curve(bp, LC_POINTS_MAX + 1, 2459500.0, 1.0),
            }},
        }
        project = Project.objects.create(name='LC plots', description='')
        import_astra_package(project, write_astra_package([star], blob_pool=bp))
        self.sparse = LightCurve.objects.get(project=project, instrument='SPARSE')
        self.dense = LightCurve.objects.get(project=project, instrument='DENSE')

    def test_auto_style_depends_on_number_of_points(self):
        self.assertEqual(_glyphs(plot_lightcurve(self.sparse.pk)[0]), ['Scatter'])
        self.assertEqual(_glyphs(plot_lightcurve(self.dense.pk)[0]), ['Line'])
        self.assertEqual(_glyphs(plot_lightcurve(self.sparse.pk, style='lines')[0]), ['Line'])

    def test_all_curves_share_one_plot_normalised(self):
        time_fig, phase_fig = plot_lightcurve(self.sparse.pk, period=1.0, binsize=0.05, all_curves=True)
        self.assertEqual([i.label['value'] for i in time_fig.legend[0].items], ['SPARSE G', 'DENSE G'])
        self.assertEqual(_glyphs(time_fig), ['Scatter', 'Line'])
        self.assertEqual(_glyphs(phase_fig), ['Scatter', 'Line'])
        # Both curves are divided by their median, so they meet around 1.
        for renderer in time_fig.renderers:
            y = np.asarray(renderer.data_source.data['y'], dtype=float)
            self.assertAlmostEqual(float(np.nanmedian(y)), 1.0, places=2)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class LightcurveUserFlagTests(TestCase):
    def setUp(self):
        bp = BlobPool()
        curve = _curve(bp, 50, 2459000.0, 20.0)
        flags = np.zeros(50, dtype=np.uint8)
        flags[10:15] = 1
        curve['b_uflag'] = bp.add_bytes(flags.tobytes())
        star = {
            'id': 'flag-star', 'alias': 'Flag Star', 'ra': 30.0, 'dec': 42.0, 'spectra': [],
            'photometry': {'lightcurves': {'TESS': curve}},
        }
        project = Project.objects.create(name='LC flags', description='')
        import_astra_package(project, write_astra_package([star], blob_pool=bp))
        self.lc = LightCurve.objects.get(project=project, instrument='TESS')

    def test_flagged_points_are_a_separate_hollow_series(self):
        time_fig, phase_fig = plot_lightcurve(self.lc.pk, period=0.1, binsize=0.05)
        for fig, n_flagged in ((time_fig, 5), (phase_fig, 10)):
            self.assertEqual([i.label['value'] for i in fig.legend[0].items], ['Light curve', 'Light curve flagged'])
            hollow = [
                r for r in fig.renderers
                if isinstance(r, GlyphRenderer) and getattr(r.glyph, 'fill_alpha', 1) == 0
            ]
            self.assertEqual(len(hollow[0].data_source.data['x']), n_flagged)
        main = next(r for r in time_fig.renderers if isinstance(r, GlyphRenderer) and r.glyph.fill_alpha != 0)
        self.assertEqual(len(main.data_source.data['x']), 45)
