"""SED photometry of ASTRA packages (format 1.1 photometry.sedPoints and model observed points)."""
import h5py
import numpy as np
from bokeh.models import GlyphRenderer
from django.test import TestCase

from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from analysis.services.analysis_plotting import plot_analysis_large
from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.converters.sed import astra_band_id
from interop.import_service import import_astra_package
from observations.plotting import plot_sed
from stars.models import Project, Star


def _point(system, passband, mag, flux, wl, flag=0, **extra):
    return {
        'system': system, 'passband': passband, 'mag': mag, 'magErr': 0.02, 'type': 'magnitude',
        'f': flux, 'fmin': flux * 0.98, 'fmax': flux * 1.02, 'l': wl, 'flag': flag, **extra,
    }


SED_POINTS = [
    _point('Gaia', 'G', 4.876, 2.84e-11, 5902.1, vizier='I/355/gaiadr3'),
    _point('Gaia', 'GBP', 4.839, 4.77e-11, 5045.4, vizier='I/355/gaiadr3'),
    _point('Johnson', 'V', 4.84, 4.33e-11, 5462.0),
    # Photometry of a bright neighbour, flagged in ISIS.
    _point('2MASS', 'H', -0.834, 2.48e-10, 16382.5, flag=8, vizier='II/246/out'),
    _point('box', '1300_1800', 6.616, 1.05e-10, 1539.3, flag=2),
]


def _package(*, observed: bool) -> bytes:
    bp = BlobPool()
    wl = np.linspace(1000.0, 30000.0, 200)
    model = {
        'id': 'sed-1', 'isBestFit': True, 'ebvSF': 0.08, 'ebvSFErr': 0.01,
        'b_modelWl': bp.add_doubles(list(wl)), 'b_modelFlux': bp.add_doubles(list(1e-11 * (5000 / wl) ** 3)),
    }
    if observed:
        model['observed'] = SED_POINTS[:2]
    star = {
        'id': 'sed-star', 'alias': 'SED Star', 'ra': 30.0, 'dec': 42.0, 'spectra': [],
        'photometry': {'id': 'ph', 'points': [], 'sedPoints': SED_POINTS, 'sedModels': [model]},
    }
    return write_astra_package([star], blob_pool=bp)


def _glyph_legends(fig):
    return [item.label['value'] for item in fig.legend[0].items]


class SedPhotometryTests(TestCase):
    def _import(self, *, observed=False):
        project = Project.objects.create(name='SED photometry', description='')
        import_astra_package(project, _package(observed=observed))
        star = Star.objects.get(project=project, name='SED Star')
        return star, Analysis.objects.get(star=star, category=AnalysisCategory.SED_FIT)

    def test_sed_plot_shows_model_and_observed_points(self):
        _, sed = self._import()
        with h5py.File(sed.datafile.path) as hdf:
            self.assertEqual(len(hdf['DATA']['Obs']), 3)          # Gaia G, BP, Johnson V
            self.assertEqual(len(hdf['DATA']['Obs_flagged']), 2)  # 2MASS H, box
        fig = plot_analysis_large(sed)
        # One legend entry per photometry source; flagged ones marked.
        self.assertEqual(
            _glyph_legends(fig), ['Gaia', 'Johnson', '2MASS (flagged)', 'box (flagged)', 'Model'],
        )
        hollow = [r for r in fig.renderers if isinstance(r, GlyphRenderer) and getattr(r.glyph, 'fill_alpha', 1) == 0]
        self.assertEqual(len(hollow), 2)
        # The small plot (lists, star page) groups the same way.
        from analysis.services.analysis_plotting import plot_analysis_figure

        self.assertIn('Gaia', _glyph_legends(plot_analysis_figure(sed)))

    def test_imported_sed_fit_counts_as_model_fit(self):
        _, sed = self._import()
        self.assertTrue(sed.fit)

    def test_model_observed_points_take_precedence(self):
        _, sed = self._import(observed=True)
        with h5py.File(sed.datafile.path) as hdf:
            self.assertEqual(len(hdf['DATA']['Obs']), 2)
            self.assertNotIn('Obs_flagged', hdf['DATA'])

    def test_star_photometry_uses_aots_band_ids(self):
        star, _ = self._import()
        bands = set(star.photometry_set.values_list('band', flat=True))
        self.assertEqual(bands, {'GAIA3.G', 'GAIA3.BP', 'JOHNSON.V', '2MASS.H'})
        # The star's SED plot finds zero points for all of them.
        fig = plot_sed(star.pk)
        hover = next(r for r in fig.renderers if isinstance(r, GlyphRenderer) and r.name == 'hover')
        self.assertEqual(len(hover.data_source.data['band']), 4)

    def test_reimport_adds_no_duplicate_photometry(self):
        star, _ = self._import()
        import_astra_package(star.project, _package(observed=False))
        self.assertEqual(star.photometry_set.count(), 4)

    def test_band_ids(self):
        self.assertEqual(astra_band_id('2MASS', 'Ks'), '2MASS.K')
        self.assertEqual(astra_band_id('Gaia', 'GRP', 'I/355/gaiadr3'), 'GAIA3.RP')
        self.assertEqual(astra_band_id('Gaia', 'G', 'I/345/gaia2'), 'GAIA2.G')
        self.assertEqual(astra_band_id('PS1', 'g'), 'PANSTAR.G')
        self.assertEqual(astra_band_id('Hipparcos', 'Hp'), 'HIPPARCOS.HP')


class SedPointExportTests(TestCase):
    def test_astra_sed_points_come_back_and_new_bands_are_added(self):
        from interop.astra_package import read_astra_package
        from interop.export_service import export_astra_package

        project = Project.objects.create(name='SED export', description='')
        import_astra_package(project, _package(observed=False))
        star = Star.objects.get(project=project, name='SED Star')
        star.photometry_set.create(band='WISE.W1', measurement=4.5, error=0.05, unit='mag', source='WISE')
        photometry = read_astra_package(export_astra_package(project, [star.pk])).stars[0]['photometry']
        self.assertEqual(photometry['points'], [])                 # ASTRA's own (empty) list, no duplicates
        self.assertEqual(photometry['sedPoints'][:len(SED_POINTS)], SED_POINTS)
        added = photometry['sedPoints'][len(SED_POINTS):]
        self.assertEqual([(p['system'], p['passband'], p['mag']) for p in added], [('WISE', 'W1', 4.5)])
