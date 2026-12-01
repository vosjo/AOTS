"""Spectral fit context from ASTRA: continuum, telluric transmission and the fit's pixel mask."""
import h5py
import numpy as np
from bokeh.models import GlyphRenderer
from django.test import TestCase

from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from analysis.services.analysis_plotting import plot_analysis_figure, plot_analysis_large
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool, BlobReader
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from stars.models import Project, Star

N = 3000
WL = np.linspace(4000.0, 5000.0, N)
# 1 = used in the fit; two ignored runs.
USED = np.ones(N, dtype=np.uint8)
USED[100:120] = 0
USED[2000:2400] = 0


def _package() -> bytes:
    bp = BlobPool()
    continuum = 1.1 + 0.0001 * (WL - 4000)
    star = {
        'id': 'ctx-star', 'alias': 'Context Star', 'ra': 30.0, 'dec': 42.0,
        'spectra': [{
            'id': 'ctx-spec', 'instrument': 'Echelle', 'time': {'bjd': 2461282.33},
            'b_wl': bp.add_doubles(list(WL)), 'b_flux': bp.add_doubles([1.0] * N),
            'fits': [{
                'id': 'ctx-fit', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 300.0,
                'b_modelWl': bp.add_doubles(list(WL)), 'b_modelFlux': bp.add_doubles([0.99] * N),
                'b_rebinFlux': bp.add_doubles([1.0] * N), 'b_rebinSig': bp.add_doubles([0.01] * N),
                'b_splines': bp.add_doubles(list(continuum)),
                'b_telluric': bp.add_doubles([0.95] * N),
                'b_ignore': bp.add_bytes(USED.tobytes()),
            }],
        }],
    }
    return write_astra_package([star], blob_pool=bp)


def _legend(fig) -> dict[str, list[bool]]:
    return {item.label['value']: [r.visible for r in item.renderers] for item in fig.legend[0].items}


class SpectralFitContextTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Fit context', description='')
        import_astra_package(self.project, _package())
        self.star = Star.objects.get(project=self.project, name='Context Star')
        self.fit = Analysis.objects.get(star=self.star, category=AnalysisCategory.SPECTRAL_FIT)

    def test_context_series_are_stored(self):
        with h5py.File(self.fit.datafile.path) as hdf:
            model = hdf['FITS']['ctx-fit']['MODEL']
            self.assertTrue({'model', 'continuum', 'telluric', 'fit_mask'} <= set(model))
            self.assertEqual(model['fit_mask'].attrs['datatype'], 'mask')
            # Transmission riding on the continuum, as ASTRA draws it.
            self.assertAlmostEqual(model['telluric']['flux'][0], 0.95 * 1.1)
            self.assertEqual(int((model['fit_mask']['flux'] == 0).sum()), 420)
            self.assertEqual(model['model'].compression, 'gzip')

    def test_detail_plot_shades_ignored_runs_and_hides_context(self):
        fig = plot_analysis_large(self.fit)
        legend = _legend(fig)
        self.assertEqual(legend['Continuum'], [False])
        self.assertEqual(legend['Telluric transmission'], [False])
        self.assertEqual(legend['Ignored in fit'], [True])
        quad = next(r for r in fig.renderers if isinstance(r, GlyphRenderer) and type(r.glyph).__name__ == 'Quad')
        left, right = quad.data_source.data['left'], quad.data_source.data['right']
        self.assertEqual(len(left), 2)
        self.assertTrue(WL[99] < left[0] < WL[100] and WL[119] < right[0] < WL[120])

    def test_small_plot_keeps_overview(self):
        legend = _legend(plot_analysis_figure(self.fit))
        self.assertIn('Ignored in fit', legend)
        self.assertNotIn('Continuum', legend)

    def test_export_keeps_original_blobs(self):
        pkg = read_astra_package(export_astra_package(self.project, [self.star.pk]))
        fit = pkg.stars[0]['spectra'][0]['fits'][0]
        reader = BlobReader(pkg.pool, pkg.manifest['blobs'])
        self.assertEqual(reader.get_bytes(fit['b_ignore']), USED.tobytes())
        self.assertEqual(len(reader.get_doubles(fit['b_splines'])), N)


class SpectralFitLabelTests(TestCase):
    def test_label_tells_fits_apart(self):
        from interop.converters.spectral_fit import spectral_fit_label

        fit = {
            'modelId': 'GAEL · synthe/processed + synthe/processed', 'nComp': 2, 'chi2': 244079.13,
            'created': '2026-09-03T15:49:33Z', 'isFlagged': True,
        }
        self.assertEqual(spectral_fit_label(fit), 'GAEL · 2 comp. · χ² 244 079 · 2026-09-03 · flagged as bad')
        self.assertEqual(
            spectral_fit_label(dict(fit, isBestFit=True)),
            'GAEL · 2 comp. · χ² 244 079 · 2026-09-03 · best · flagged as bad',
        )
        self.assertEqual(spectral_fit_label({'chi2': 1.234}), 'Spectral fit · 1 comp. · χ² 1.23')
        self.assertEqual(spectral_fit_label({'label': 'Mine'}), 'Mine')

    def test_imported_fit_keeps_model_grid_and_date(self):
        from analysis.auxil.fileio import read2dict
        from analysis.auxil.multi_fit_hdf5 import list_fits

        project = Project.objects.create(name='Fit label', description='')
        bp = BlobPool()
        wl = [4000.0 + i for i in range(10)]
        star = {
            'id': 'lbl', 'alias': 'Label Star', 'ra': 1.0, 'dec': 2.0,
            'spectra': [{
                'id': 'lbl-spec', 'instrument': 'Echelle', 'time': {'bjd': 2461282.33},
                'b_wl': bp.add_doubles(wl), 'b_flux': bp.add_doubles([1.0] * 10),
                'fits': [{
                    'id': 'lbl-fit', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 300.0,
                    'modelId': 'GAEL · synthe/processed', 'chi2': 12.5, 'created': '2026-08-31T15:02:08Z',
                    'b_modelWl': bp.add_doubles(wl), 'b_modelFlux': bp.add_doubles([0.99] * 10),
                }],
            }],
        }
        import_astra_package(project, write_astra_package([star], blob_pool=bp))
        fit_analysis = Analysis.objects.get(project=project, category=AnalysisCategory.SPECTRAL_FIT)
        meta = list_fits(read2dict(fit_analysis.datafile.path), category='spectral_fit')[0]
        self.assertEqual(meta['label'], 'GAEL · 1 comp. · χ² 12.5 · 2026-08-31 · best')
        self.assertEqual(meta['method'], 'GAEL · synthe/processed')
        self.assertEqual(meta['created'], '2026-08-31T15:02:08Z')


class FlaggedFitTests(TestCase):
    """A fit ASTRA flagged as bad is marked; a best (adopted) fit stays the default anyway."""

    def setUp(self):
        bp = BlobPool()
        wl = [4000.0 + i for i in range(10)]

        def fit(fit_id, level, **extra):
            return {
                'id': fit_id, 'teff': 20000.0, 'teffErr': 300.0, 'created': '2026-09-03T10:00:00Z',
                'b_modelWl': bp.add_doubles(wl), 'b_modelFlux': bp.add_doubles([level] * 10), **extra,
            }

        star = {
            'id': 'flag-star', 'alias': 'Flag Star', 'ra': 1.0, 'dec': 2.0,
            'spectra': [{
                'id': 'flag-spec', 'instrument': 'Echelle', 'time': {'bjd': 2461282.33},
                'b_wl': bp.add_doubles(wl), 'b_flux': bp.add_doubles([1.0] * 10),
                'fits': [
                    fit('bad-best', 0.5, isBestFit=True, isFlagged=True),
                    fit('good', 0.9),
                    fit('bad-other', 0.7, isFlagged=True),   # appended to the container
                ],
            }],
        }
        self.project = Project.objects.create(name='Flagged fits', description='')
        import_astra_package(self.project, write_astra_package([star], blob_pool=bp))
        self.analysis = Analysis.objects.get(project=self.project, category=AnalysisCategory.SPECTRAL_FIT)

    def test_flag_reaches_fit_rows(self):
        rows = {f.external_id or f.fit_id: f for f in self.analysis.fits.all()}
        self.assertTrue(rows['bad-best'].is_flagged)
        self.assertTrue(rows['bad-best'].is_best_fit)
        self.assertFalse(rows['good'].is_flagged)
        self.assertTrue(rows['bad-other'].is_flagged)
        self.assertEqual(rows['bad-other'].label, 'Spectral fit · 1 comp. · 2026-09-03 · flagged as bad')
        self.assertIn('best · flagged as bad', rows['bad-best'].label)

    def test_api_lists_flag(self):
        from analysis.api.serializers import AnalysisDetailSerializer

        fits = AnalysisDetailSerializer(self.analysis, context={}).data['fits']
        self.assertEqual(
            {f['id']: f['is_flagged'] for f in fits}, {'bad-best': True, 'good': False, 'bad-other': True},
        )

    def test_best_fit_is_shown_even_when_flagged(self):
        from analysis.services.analysis_plotting import plot_analysis_figure

        def model_levels(fig):
            return {
                round(float(r.data_source.data['y'][0]), 2) for r in fig.renderers
                if isinstance(r, GlyphRenderer) and type(r.glyph).__name__ == 'Line'
                and len(r.data_source.data.get('y', [])) == 10 and r.data_source.data['y'][0] != 1.0
            }

        # "best" means adopted in ASTRA; the bad flag only keeps its RVs out.
        self.assertEqual(model_levels(plot_analysis_figure(self.analysis)), {0.5})
        self.assertEqual(model_levels(plot_analysis_figure(self.analysis, fit_id='good')), {0.9})
        # Its parameters are the analysis parameters.
        self.assertTrue(self.analysis.parameter_set.filter(name='teff').exists())
