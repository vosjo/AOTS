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

WL = [4000.0 + i for i in range(30)]


def _package() -> bytes:
    """A star with fields AOTS does not model on every level."""
    bp = BlobPool()
    star = {
        'id': 'rt-star', 'alias': 'Roundtrip Star', 'ra': 30.0, 'dec': 42.0,
        'galU': -2.0, 'bibcodes': ['2024A&A...686A.164W'], 'sourceId': '346231302441905920',
        'gmag': 4.86, 'e_gmag': 0.011, 'plx': 12.07, 'e_plx': 0.95,
        'spectra': [{
            'id': 'rt-spec', 'instrument': 'Echelle', 'modeKey': 'OES',
            'time': {'bjd': 2461282.33, 'exp': 300, 'scale': 'BJD', 'val': 2461282.33},
            'b_wl': bp.add_doubles(WL), 'b_flux': bp.add_doubles([1.0] * len(WL)),
            'b_err': bp.add_doubles([0.01] * len(WL)),
            'fits': [{
                'id': 'rt-fit', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 300.0,
                'hasTelluric': True, 'tellPwv': 3.95, 'modelId': 'GAEL',
                'b_modelWl': bp.add_doubles(WL), 'b_modelFlux': bp.add_doubles([0.99] * len(WL)),
                'b_telluric': bp.add_doubles([0.9] * len(WL)),
                'b_ignore': bp.add_bytes(bytes([1, 0] * (len(WL) // 2))),
            }],
        }],
        'rv': {
            'id': 'rt-rv', 'logP': -12.5,
            'points': [
                {'id': 'p1', 'rv': -6.7, 'errFormal': 0.0, 'errSys': 20.0, 'rvManual': -6.7,
                 'source': 'manual', 'time': {'bjd': 2435858.56, 'scale': 'BJD', 'val': 2435858.56}},
                {'id': 'p2', 'rv': 25.0, 'errFormal': 0.5, 'source': 'spectral_fit', 'rvSource': 1,
                 'spectrumId': 'rt-spec', 'time': {'bjd': 2435860.0, 'scale': 'BJD', 'val': 2435860.0}},
            ],
            'fits': [{'id': 'rt-rvfit', 'isBestFit': True, 'K': 40.0, 'gamma': 1.0,
                      'period': 2.5, 'phi': 0.1, 't0': 0, 'chi2': 20.3, 'rms': 14.1}],
        },
        'photometry': {
            'id': 'rt-phot',
            'lightcurves': {'ATLAS': {
                'n': 4, 'filters': ['o', 'c'],
                'b_val': bp.add_doubles([57620.6, 57621.6, 57622.6, 57623.6]),
                'b_scale': bp.add_bytes(bytes([1] * 4)),
                'b_bjd': bp.add_doubles([2457621.1, 2457622.1, 2457623.1, 2457624.1]),
                'b_flux': bp.add_doubles([10.0, 20.0, 11.0, 21.0]),
                'b_uflag': bp.add_bytes(bytes([0, 1, 0, 0])),
                'b_fidx': bp.add_bytes(bytes([0, 1, 0, 1])),
            }},
            'sedModels': [{'id': 'rt-sed', 'isBestFit': True, 'ruwe': 6.55,
                           'components': [{'idx': 1, 'M': {'v': 13, 'u': 267, 'd': 10}}]}],
        },
    }
    return write_astra_package([star], blob_pool=bp)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class OriginalRoundtripTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Roundtrip', description='')
        import_astra_package(self.project, _package())
        self.star = Star.objects.get(project=self.project, name='Roundtrip Star')

    def _export(self):
        pkg = read_astra_package(export_astra_package(self.project, [self.star.pk]))
        return pkg.stars[0], BlobReader(pkg.pool, pkg.manifest['blobs'])

    def test_fields_aots_does_not_model_come_back(self):
        star, reader = self._export()
        self.assertEqual((star['galU'], star['bibcodes'], star['sourceId']),
                         (-2.0, ['2024A&A...686A.164W'], '346231302441905920'))

        spectrum = star['spectra'][0]
        self.assertEqual(spectrum['modeKey'], 'OES')
        np.testing.assert_allclose(reader.get_doubles(spectrum['b_err']), [0.01] * len(WL))
        fit = spectrum['fits'][0]
        self.assertEqual((fit['tellPwv'], fit['modelId'], fit['hasTelluric']), (3.95, 'GAEL', True))
        self.assertEqual(reader.get_bytes(fit['b_ignore']), bytes([1, 0] * (len(WL) // 2)))

        rv = star['rv']
        self.assertEqual(rv['logP'], -12.5)
        points = {p['id']: p for p in rv['points']}
        self.assertEqual(set(points), {'p1', 'p2'})
        self.assertEqual((points['p1']['rvManual'], points['p1']['source']), (-6.7, 'manual'))
        self.assertEqual((points['p2']['rvSource'], points['p2']['spectrumId']), (1, 'rt-spec'))
        self.assertEqual((rv['fits'][0]['chi2'], rv['fits'][0]['t0']), (20.3, 0))

        lc = star['photometry']['lightcurves']['ATLAS']
        self.assertEqual(reader.get_bytes(lc['b_scale']), bytes([1] * 4))   # MJD stays MJD
        self.assertEqual(reader.get_bytes(lc['b_uflag']), bytes([0, 1, 0, 0]))
        sed = star['photometry']['sedModels'][0]
        self.assertEqual((sed['isBestFit'], sed['ruwe']), (True, 6.55))
        self.assertEqual(sed['components'][0]['M'], {'v': 13, 'u': 267, 'd': 10})
        self.assertEqual(star['photometry']['id'], 'rt-phot')

    def test_changes_in_aots_win(self):
        self.star.name = 'Renamed Star'
        self.star.save()
        Analysis.objects.filter(star=self.star, category=AnalysisCategory.SPECTRAL_FIT).delete()
        LightCurve.objects.filter(star=self.star, passband='c').delete()

        star, reader = self._export()
        self.assertEqual(star['alias'], 'Renamed Star')
        self.assertEqual(star['spectra'][0]['fits'], [])
        # A curve lost points, so AOTS rebuilds it instead of the stale original.
        lc = star['photometry']['lightcurves']['ATLAS']
        self.assertEqual((lc['n'], lc['filters']), (2, ['o']))

    def test_gaia_values_are_imported_and_stay_star_fields(self):
        from analysis.models import Parameter

        self.assertAlmostEqual(self.star.photometry_set.get(band='GAIA3.G').measurement, 4.86)
        parallax = Parameter.objects.get(star=self.star, name='parallax', parameter_source__name='Gaia DR3')
        self.assertAlmostEqual(parallax.value, 12.07)

        star, _ = self._export()
        self.assertAlmostEqual(star['gmag'], 4.86)
        self.assertNotIn('GAIA3.G', {p.get('filter') for p in star['photometry'].get('points') or []})
