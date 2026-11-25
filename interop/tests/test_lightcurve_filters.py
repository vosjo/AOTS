import tempfile

import numpy as np
from django.test import TestCase, override_settings

from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool, BlobReader
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from observations.models import LightCurve
from stars.models import Project, Star

FILTERS = ['o', 'c', 'H']


def _atlas_star(bp: BlobPool) -> dict:
    # Interleaved filters with clearly different flux levels per filter.
    fidx = np.array([0, 1, 0, 2, 1, 0], dtype=np.uint8)
    bjd = 2459000.0 + np.arange(len(fidx), dtype=float)
    flux = np.array([10.0, 20.0, 10.5, 1.0, 21.0, 11.0])
    return {
        'id': 'star-atlas', 'alias': 'ATLAS Star', 'ra': 30.0, 'dec': 42.0, 'spectra': [],
        'photometry': {
            'lightcurves': {
                'ATLAS': {
                    'n': len(fidx),
                    'b_bjd': bp.add_doubles(list(bjd)),
                    'b_flux': bp.add_doubles(list(flux)),
                    'b_ferr': bp.add_doubles([0.1] * len(fidx)),
                    'b_fidx': bp.add_bytes(fidx.tobytes()),
                    'filters': FILTERS,
                },
            },
            'lcFits': {'ATLAS': [{
                'id': 'lc-fit-c', 'filter': 'c', 'isBestFit': True, 'period': 1.5,
                'incl': 75.0, 'inclErr': 2.0, 'inclErrUp': 1.0, 'inclErrDown': 3.0, 'q': None,
            }]},
        },
    }


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class LightcurveFilterTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='LC filters', description='')
        bp = BlobPool()
        import_astra_package(self.project, write_astra_package([_atlas_star(bp)], blob_pool=bp))
        self.star = Star.objects.get(project=self.project, name='ATLAS Star')

    def test_import_splits_filters(self):
        curves = {lc.passband: lc for lc in LightCurve.objects.filter(star=self.star)}
        self.assertEqual(set(curves), set(FILTERS))
        self.assertEqual(curves['o'].instrument, 'ATLAS o')
        _, flux, _ = curves['c'].get_lightcurve()
        np.testing.assert_allclose(sorted(flux), [20.0, 21.0])

        fit = Analysis.objects.get(star=self.star, category=AnalysisCategory.LIGHTCURVE_FIT)
        self.assertEqual(fit.lightcurve_id, curves['c'].pk)

    def test_export_merges_filters_per_source(self):
        pkg = read_astra_package(export_astra_package(self.project, [self.star.pk]))
        photometry = pkg.stars[0]['photometry']
        self.assertEqual(list(photometry['lightcurves']), ['ATLAS'])
        lc = photometry['lightcurves']['ATLAS']
        self.assertEqual(lc['n'], 6)

        reader = BlobReader(pkg.pool, pkg.manifest['blobs'])
        fidx = np.frombuffer(reader.get_bytes(lc['b_fidx']), dtype=np.uint8)
        flux = reader.get_doubles(lc['b_flux'])
        by_filter = {lc['filters'][i]: [] for i in set(fidx)}
        for i, value in zip(fidx, flux, strict=True):
            by_filter[lc['filters'][i]].append(value)
        self.assertEqual(sorted(by_filter['c']), [20.0, 21.0])
        self.assertEqual(by_filter['H'], [1.0])

        self.assertEqual(photometry['lcFits']['ATLAS'][0]['filter'], 'c')

    def test_lc_fit_inclination_is_ingested_and_exported(self):
        from analysis.models import Parameter

        fit = Analysis.objects.get(star=self.star, category=AnalysisCategory.LIGHTCURVE_FIT)
        incl = Parameter.objects.get(analysis=fit, name='incl')
        self.assertEqual((incl.value, incl.error_l, incl.error_u, incl.unit), (75.0, 3.0, 1.0, 'deg'))

        exported = read_astra_package(export_astra_package(self.project, [self.star.pk]))
        lc_fit = exported.stars[0]['photometry']['lcFits']['ATLAS'][0]
        self.assertEqual(lc_fit['id'], 'lc-fit-c')
        self.assertEqual(lc_fit['incl'], 75.0)
        self.assertEqual((lc_fit['inclErrUp'], lc_fit['inclErrDown']), (1.0, 3.0))
        # ASTRA's null q was not stored as 0, so nothing comes back for it.
        self.assertNotIn('q', lc_fit)
