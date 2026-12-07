"""RV points measured on a spectrum link to it in the RV plots."""
from bokeh.models import GlyphRenderer, TapTool
from django.test import TestCase

from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from analysis.services.analysis_plotting import plot_analysis_large, plot_rv_phase
from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.import_service import import_astra_package
from observations.models import Spectrum
from stars.models import Project


def _time(bjd):
    return {'bjd': bjd, 'scale': 'BJD', 'val': bjd}


def _package() -> bytes:
    bp = BlobPool()
    wl = [4000.0 + i for i in range(20)]
    star = {
        'id': 'link-star', 'alias': 'Link Star', 'ra': 30.0, 'dec': 42.0,
        'spectra': [{
            'id': 'link-spec', 'instrument': 'Echelle', 'time': _time(2461282.33),
            'b_wl': bp.add_doubles(wl), 'b_flux': bp.add_doubles([1.0] * 20),
        }],
        'rv': {
            'id': 'link-rv',
            'points': [
                {'id': 'p1', 'rv': -10.0, 'errFormal': 1.0, 'source': 'spectral_fit',
                 'spectrumId': 'link-spec', 'time': _time(2461282.33)},
                {'id': 'p2', 'rv': 20.0, 'errFormal': 1.0, 'source': 'csv_import', 'time': _time(2461283.0)},
                {'id': 'p3', 'rv': 5.0, 'errFormal': 1.0, 'source': 'csv_import', 'time': _time(2461284.0)},
            ],
            'fits': [{'id': 'link-fit', 'isBestFit': True, 'K': 15.0, 'gamma': 5.0, 'period': 2.0, 'phi': 0.0}],
        },
    }
    return write_astra_package([star], blob_pool=bp)


def _rings(fig):
    return [r for r in fig.renderers if isinstance(r, GlyphRenderer) and 'url' in r.data_source.data]


class RvSpectrumLinkTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='RV links', description='')
        import_astra_package(self.project, _package())
        self.rv = Analysis.objects.get(project=self.project, category=AnalysisCategory.RV_CURVE)
        self.spectrum = Spectrum.objects.get(project=self.project)

    def test_point_links_to_its_spectrum(self):
        fig = plot_analysis_large(self.rv)
        (ring,) = _rings(fig)
        self.assertEqual(list(ring.data_source.data['url']), [f'/w/{self.project.slug}/observations/spectra/{self.spectrum.pk}/'])
        self.assertEqual(list(ring.data_source.data['y']), [-10.0])
        self.assertEqual([t.callback.url for t in fig.tools if isinstance(t, TapTool)], ['@url'])

    def test_folded_plot_links_both_cycles(self):
        (ring,) = _rings(plot_rv_phase(self.rv))
        self.assertEqual(len(ring.data_source.data['url']), 2)

    def test_deleted_spectrum_is_not_linked(self):
        self.spectrum.delete()
        self.assertEqual(_rings(plot_analysis_large(self.rv)), [])
