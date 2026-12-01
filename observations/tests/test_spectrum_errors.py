"""Error band of the spectrum plot."""
import numpy as np
from astropy.io import fits
from bokeh.models import GlyphRenderer
from django.test import TestCase

from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.import_service import import_astra_package
from observations.models import Spectrum
from observations.plotting import plot_spectrum
from observations.services.fits_io import read_specfile_errors
from stars.models import Project

N = 400
WL = np.linspace(4000.0, 5000.0, N)


def _glyphs(fig, name):
    return [r for r in fig.renderers if isinstance(r, GlyphRenderer) and type(r.glyph).__name__ == name]


class SpectrumErrorBandTests(TestCase):
    def _spectrum(self, *, with_errors=True):
        bp = BlobPool()
        flux = 1.0 + 0.01 * np.sin(WL / 10)
        spec = {
            'id': 'err-spec', 'instrument': 'Echelle', 'time': {'bjd': 2461282.33},
            'b_wl': bp.add_doubles(list(WL)), 'b_flux': bp.add_doubles(list(flux)),
        }
        if with_errors:
            spec['b_err'] = bp.add_doubles(list(0.02 * flux))
        project = Project.objects.create(name='Errors', description='')
        star = {'id': 'err-star', 'alias': 'Error Star', 'ra': 30.0, 'dec': 42.0, 'spectra': [spec]}
        import_astra_package(project, write_astra_package([star], blob_pool=bp))
        return project, Spectrum.objects.get(project=project)

    def test_band_follows_the_normalized_spectrum(self):
        project, spectrum = self._spectrum()
        fig = plot_spectrum(spectrum.pk, rebin=1, project=project).tabs[0].child
        band = _glyphs(fig, 'VArea')[0].data_source.data
        y = np.asarray(_glyphs(fig, 'Line')[0].data_source.data['y'])
        np.testing.assert_allclose((np.asarray(band['y2']) - y) / y, 0.02, rtol=1e-6)
        self.assertEqual([item.label['value'] for item in fig.legend[0].items], ['±1σ error', 'Spectrum'])
        self.assertEqual(fig.legend[0].click_policy, 'hide')

    def test_rebinned_errors_shrink(self):
        project, spectrum = self._spectrum()
        fig = plot_spectrum(spectrum.pk, rebin=4, project=project).tabs[0].child
        band = _glyphs(fig, 'VArea')[0].data_source.data
        y = np.asarray(_glyphs(fig, 'Line')[0].data_source.data['y'])
        self.assertAlmostEqual(float(np.median((np.asarray(band['y2']) - y) / y)), 0.01, places=4)

    def test_no_band_without_errors(self):
        project, spectrum = self._spectrum(with_errors=False)
        fig = plot_spectrum(spectrum.pk, project=project).tabs[0].child
        self.assertEqual(_glyphs(fig, 'VArea'), [])
        self.assertFalse(fig.legend)

    def test_inverse_variance_columns(self):
        _, spectrum = self._spectrum(with_errors=False)
        specfile = spectrum.specfile_set.first()
        ivar = np.full(N, 1 / 0.05 ** 2)
        hdu = fits.BinTableHDU.from_columns([
            fits.Column(name='loglam', format='D', array=np.log10(WL)),
            fits.Column(name='flux', format='D', array=np.ones(N)),
            fits.Column(name='ivar', format='D', array=ivar),
        ])
        fits.HDUList([fits.PrimaryHDU(), hdu]).writeto(specfile.specfile.path, overwrite=True)
        np.testing.assert_allclose(read_specfile_errors(specfile, N), 0.05)
        self.assertIsNone(read_specfile_errors(specfile, N + 1))
