"""All spectra of a star in one plot (spectrum detail page, scope 'all')."""
import numpy as np
from bokeh.models import GlyphRenderer
from django.test import TestCase
from rest_framework.test import APIClient

from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.import_service import import_astra_package
from observations.api.serializers import SpectrumDetailSerializer
from observations.models import Spectrum
from observations.plotting import STAR_SPECTRUM_HIGHLIGHT, plot_spectrum
from stars.models import Project

N = 400
WL = np.linspace(4000.0, 5000.0, N)


def _lines(fig):
    return [r for r in fig.renderers if isinstance(r, GlyphRenderer) and type(r.glyph).__name__ == 'Line']


class StarSpectraPlotTests(TestCase):
    def setUp(self):
        bp = BlobPool()
        spectra = []
        for i, (bjd, level) in enumerate([(2461282.3, 100.0), (2461290.4, 2000.0), (2461300.5, 5.0)]):
            spectra.append({
                'id': f'spec-{i}', 'instrument': 'Echelle', 'time': {'bjd': bjd},
                'b_wl': bp.add_doubles(list(WL)),
                'b_flux': bp.add_doubles(list(level * (1.0 + 0.01 * np.sin(WL / 10)))),
            })
        self.project = Project.objects.create(name='AllSpectra', description='', is_public=True)
        star = {'id': 'all-star', 'alias': 'All Star', 'ra': 30.0, 'dec': 42.0, 'spectra': spectra}
        other = {'id': 'other-star', 'alias': 'Other Star', 'ra': 200.0, 'dec': -20.0,
                 'spectra': [dict(spectra[0], id='other-spec')]}
        import_astra_package(self.project, write_astra_package([star, other], blob_pool=bp))
        self.spectra = list(Spectrum.objects.filter(star__name='All Star').order_by('hjd'))
        self.assertEqual(len(self.spectra), 3)

    def test_all_spectra_of_the_star_in_one_plot(self):
        current = self.spectra[1]
        tabs = plot_spectrum(current.pk, project=self.project, all_spectra=True)
        self.assertEqual(len(tabs.tabs), 1)
        self.assertEqual(tabs.tabs[0].title, 'All 3 spectra')
        fig = tabs.tabs[0].child
        lines = _lines(fig)
        self.assertEqual(len(lines), 3)            # the other star's spectrum is not included
        labels = [item.label['value'] for item in fig.legend[0].items]
        self.assertEqual(sum('(this spectrum)' in label for label in labels), 1)
        self.assertIn('(this spectrum)', labels[1])  # ordered by time
        self.assertEqual(lines[1].glyph.line_color, STAR_SPECTRUM_HIGHLIGHT)
        self.assertNotEqual(lines[0].glyph.line_color, lines[2].glyph.line_color)
        self.assertEqual(fig.legend[0].click_policy, 'hide')

    def test_without_normalization_each_spectrum_divided_by_its_median(self):
        fig = plot_spectrum(self.spectra[0].pk, normalize=False, project=self.project,
                            all_spectra=True).tabs[0].child
        for line in _lines(fig):
            self.assertAlmostEqual(float(np.median(line.data_source.data['y'])), 1.0, places=2)
        self.assertEqual(fig.yaxis[0].axis_label, 'Relative flux (÷ median)')

    def test_single_plot_unchanged(self):
        tabs = plot_spectrum(self.spectra[0].pk, project=self.project)
        self.assertEqual(len(_lines(tabs.tabs[0].child)), 1)

    def test_serializer_counts_the_stars_spectra(self):
        data = SpectrumDetailSerializer(self.spectra[0]).data
        self.assertEqual(data['star_spectrum_count'], 3)

    def test_api_all_parameter(self):
        client = APIClient()
        url = f'/api/observations/spectra/{self.spectra[0].pk}/plot/'
        single = client.get(url, {'part': 'spec'}, HTTP_PROJECTID=str(self.project.pk))
        overlay = client.get(url, {'part': 'spec', 'all': '1'}, HTTP_PROJECTID=str(self.project.pk))
        self.assertEqual(single.status_code, 200)
        self.assertEqual(overlay.status_code, 200)
        self.assertIn('All 3 spectra', str(overlay.json()['spec']))
        self.assertNotIn('All 3 spectra', str(single.json()['spec']))
