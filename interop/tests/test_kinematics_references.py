"""Galactic kinematics and literature (bibcodes) from ASTRA on the star page."""
from django.test import TestCase

from analysis.models import Parameter
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from stars.api.star_detail import build_star_detail_payload
from stars.auxil import get_params
from stars.models import Project, Star
from stars.services.references import describe_bibcode

BIBCODES = ['2018A&A...620A.172Z', '2024A&A...686A.164W']


def _package(**extra) -> bytes:
    star = {
        'id': 'kin-star', 'alias': 'Kin Star', 'ra': 30.0, 'dec': 42.0, 'spectra': [],
        'galU': -2.0, 'galEU': 1.9, 'galV': -14.2, 'galEV': 2.0,
        'galW': -14.1, 'galEW': 1.55, 'galEWUp': 1.3, 'galEWDown': 1.8,
        'galX': -8.457, 'galEX': 0.049, 'galY': 0.0536, 'galEY': 0.004, 'galZ': -0.026, 'galEZ': 0.002,
        'galPThin': 0.97, 'galEPThin': 0.01, 'galPThick': 0.03, 'galEPThick': 0.01, 'galPHalo': 0.0,
        'teff': 10600.0, 'e_teff': 20.0,
        'bibcodes': BIBCODES, **extra,
    }
    return write_astra_package([star], blob_pool=BlobPool())


class KinematicsReferencesTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Kinematics', description='')
        import_astra_package(self.project, _package())
        self.star = Star.objects.get(project=self.project, name='Kin Star')

    def test_kinematics_become_parameters(self):
        w = Parameter.objects.get(star=self.star, name='gal_w', average=False)
        self.assertEqual((w.value, w.error_l, w.error_u, w.unit), (-14.1, 1.8, 1.3, 'km/s'))
        self.assertEqual(Parameter.objects.get(star=self.star, name='gal_x', average=False).unit, 'kpc')
        # A probability of 0 is a value, not ASTRA's "unset".
        self.assertEqual(Parameter.objects.get(star=self.star, name='p_halo', average=False).value, 0.0)

    def test_star_page_panels(self):
        payload = build_star_detail_payload(self.star)
        kin = payload['kinematics']
        self.assertEqual([r['name'] for r in kin['velocity']], ['gal_u', 'gal_v', 'gal_w', 'speed'])
        self.assertEqual([r['name'] for r in kin['position']], ['gal_x', 'gal_y', 'gal_z', 'radius'])
        self.assertEqual([r['name'] for r in kin['populations']], ['p_thin', 'p_thick', 'p_halo'])
        self.assertTrue(kin['velocity'][-1]['value'].startswith('20.'))
        self.assertEqual(kin['velocity'][2]['value'], '-14.1 +1.3/−1.8')
        refs = payload['references']
        self.assertEqual([r['bibcode'] for r in refs], BIBCODES)
        self.assertEqual(refs[1]['text'], 'A&A 686, A164 (2024)')
        self.assertEqual(refs[1]['url'], 'https://ui.adsabs.harvard.edu/abs/2024A%26A...686A.164W/abstract')

    def test_kinematics_stay_out_of_parameter_table(self):
        names = {row['pinfo'].name for comp in get_params(self.star.pk) for row in comp['params']}
        self.assertIn('teff', names)
        self.assertFalse({n for n in names if n.startswith('gal_') or n.startswith('p_')})

    def test_reimport_adds_new_references_only(self):
        import_astra_package(self.project, _package(bibcodes=[*BIBCODES, '2016AJ....152...40G']))
        self.assertEqual(self.star.references.count(), 3)

    def test_export_writes_bibcodes(self):
        star = read_astra_package(export_astra_package(self.project, [self.star.pk])).stars[0]
        self.assertEqual(star['bibcodes'], BIBCODES)
        self.assertEqual(star['galPHalo'], 0.0)

    def test_star_without_kinematics(self):
        bare = Star.objects.create(project=self.project, name='Bare', ra=1.0, dec=2.0)
        payload = build_star_detail_payload(bare)
        self.assertIsNone(payload['kinematics'])
        self.assertEqual(payload['references'], [])


class BibcodeTests(TestCase):
    def test_describe(self):
        self.assertEqual(describe_bibcode('2017ApJ...844..103T')['text'], 'ApJ 844, 103 (2017)')
        self.assertEqual(describe_bibcode('1998MNRAS.301L..23X')['text'], 'MNRAS 301, L23 (1998)')
        self.assertEqual(describe_bibcode('2020arXiv200112345B')['text'], 'arXiv:2001.12345 (2020)')
        self.assertEqual(describe_bibcode('not a bibcode')['text'], 'not a bibcode')
