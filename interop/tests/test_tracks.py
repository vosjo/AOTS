"""Evolutionary track fits from ASTRA (package format 1.2)."""
from django.test import TestCase

from analysis.models import Parameter
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from stars.api.star_detail import build_star_detail_payload
from stars.auxil import get_params
from stars.models import Project, Star

TRK = {
    'family': 'sdfit hot subdwarfs', 'plane': 'kiel', 'fitId': 'trk-1', 'stale': True, 'inRegion': 1,
    'bounded': '', 'inputs': 'Teff, log g', 'fracPostEhb': 0.12,
    'values': {
        'core_mass': [0.46, 0.02, None, None], 'env_mass': [0.0012, 0.0004, 0.0006, 0.0003],
        'mass': [0.47, 0.02, None, None], 'age': [65.0, 20.0, 25.0, 15.0], 'age_max': [150.0, 10.0, None, None],
        'age_he0': [None, None, None, None], 'he_c': [0.55, 0.1, None, None], 'eep': [310.0, 12.0, None, None],
    },
}
TRACK_FITS = [{'id': 'trk-1', 'family': 'sdfit hot subdwarfs', 'adopted': True, 'values': {'total_mass': 0.47}}]


class TrackFitTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Tracks', description='')
        star = {'id': 'trk-star', 'alias': 'Track Star', 'ra': 1.0, 'dec': 2.0, 'spectra': [],
                'trk': TRK, 'trackFits': TRACK_FITS}
        import_astra_package(self.project, write_astra_package([star], blob_pool=BlobPool()))
        self.star = Star.objects.get(project=self.project)

    def test_values_become_parameters(self):
        params = {p.name: p for p in Parameter.objects.filter(star=self.star, average=False, component=1)}
        self.assertEqual(set(params), {'m_core', 'm_env', 'm_track', 'age', 'age_max', 'y_c', 'eep'})
        age = params['age']
        self.assertEqual((age.value, age.error_l, age.error_u, age.unit), (65.0, 15.0, 25.0, 'Myr'))
        self.assertEqual(params['m_track'].unit, 'solMass')

    def test_star_page_panel(self):
        tracks = build_star_detail_payload(self.star)['tracks']
        self.assertEqual(tracks['family'], 'sdfit hot subdwarfs')
        self.assertEqual(tracks['plane'], 'Kiel (Teff, log g)')
        self.assertTrue(tracks['stale'])
        self.assertEqual(tracks['rows'][0]['name'], 'm_track')
        names = {row['pinfo'].name for comp in get_params(self.star.pk) for row in comp['params']}
        self.assertFalse(names & {'m_track', 'age', 'eep'})

    def test_export_returns_track_data(self):
        exported = read_astra_package(export_astra_package(self.project, [self.star.pk])).stars[0]
        self.assertEqual((exported['trk'], exported['trackFits']), (TRK, TRACK_FITS))

    def test_reimport_replaces_values(self):
        star = {'id': 'trk-star', 'alias': 'Track Star', 'ra': 1.0, 'dec': 2.0, 'spectra': [],
                'trk': dict(TRK, values={'mass': [0.5, 0.01, None, None]})}
        import_astra_package(self.project, write_astra_package([star], blob_pool=BlobPool()))
        names = set(Parameter.objects.filter(star=self.star, average=False, component=1).values_list('name', flat=True))
        self.assertEqual(names, {'m_track'})
