"""VizieR / SIMBAD with mirror fallback (CDS was down in December 2026)."""
from unittest.mock import patch

import astropy.units as u
from astropy.coordinates import SkyCoord
from django.test import SimpleTestCase, TestCase

from stars.models import Project, Star
from stars.services import cds
from stars.services.vizier_photometry import import_photometry_from_vizier_for_star


class MirrorTests(SimpleTestCase):
    def setUp(self):
        cds._preferred.clear()

    def test_next_mirror_after_an_error_and_remember_it(self):
        calls = []

        def call(server):
            calls.append(server)
            if server == 'vizier.cds.unistra.fr':
                raise ConnectionError('404 page unavailable')
            return f'answer from {server}'

        self.assertEqual(cds._with_mirrors('VizieR', cds.VIZIER_SERVERS, call), 'answer from vizier.cfa.harvard.edu')
        self.assertEqual(calls, ['vizier.cds.unistra.fr', 'vizier.cfa.harvard.edu'])
        calls.clear()
        cds._with_mirrors('VizieR', cds.VIZIER_SERVERS, call)
        self.assertEqual(calls, ['vizier.cfa.harvard.edu'])   # the working mirror first

    def test_all_down(self):
        def call(server):
            raise TimeoutError(server)

        with self.assertRaises(cds.CdsUnavailable) as ctx:
            cds._with_mirrors('SIMBAD', cds.SIMBAD_SERVERS, call)
        self.assertIn('simbad.harvard.edu: TimeoutError', str(ctx.exception))

    def test_vizier_uses_the_mirror_server(self):
        servers = []

        def fake_query(self, coordinates, radius):
            servers.append(self.VIZIER_SERVER)
            if 'cds.unistra' in self.VIZIER_SERVER:
                raise ConnectionError('down')
            return []

        with patch('astroquery.vizier.VizierClass.query_region', fake_query):
            cds.vizier_query_region('II/246/out', ['Jmag'], SkyCoord(1, 2, unit='deg'), 1 * u.arcsec)
        self.assertEqual(servers, ['vizier.cds.unistra.fr', 'vizier.cfa.harvard.edu'])

    def test_simbad_query_on_mirror_with_float_coordinates(self):
        class Session:
            def __init__(self):
                self.urls = []

            def post(self, url, **kwargs):
                self.urls.append(url)
                if 'cds.unistra' in url:
                    return type('R', (), {'status_code': 404, 'text': 'Page unavailable'})()
                return type('R', (), {'status_code': 200, 'text': 'main_id,RA,dec,sp_type\n* gam02 And,30.97,42.33,B8V\n'})()

        rows = cds.simbad_query("SELECT main_id FROM basic", session=Session())
        self.assertEqual(rows, [{'main_id': '* gam02 And', 'ra': 30.97, 'dec': 42.33, 'sp_type': 'B8V'}])

    def test_adql_string(self):
        self.assertEqual(cds.adql_string(" O'Brien "), "O''Brien")


class VizierUnreachableTests(TestCase):
    def test_reports_unreachable_instead_of_no_photometry(self):
        project = Project.objects.create(name='Mirrors', description='')
        star = Star.objects.create(project=project, name='S', ra=1.0, dec=2.0)
        with patch.object(cds, 'vizier_query_region', side_effect=cds.CdsUnavailable('VizieR is not reachable (...).')):
            result = import_photometry_from_vizier_for_star(star)
        self.assertEqual((result.status, result.message), ('error', 'VizieR is not reachable (...).'))


SESAME_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Sesame><Target option="S"><name>gam02 And</name>
  <Resolver name="Sca=Simbad (CfA, via client/server)">
    <jradeg>30.97815845</jradeg><jdedeg>42.33091142</jdedeg>
    <spType>B9.5V+A0V</spType><oname>* gam02 And</oname>
    <alias>HD 12534</alias><alias>Gaia DR3 346231302441905920</alias>
  </Resolver></Target></Sesame>"""
NOTHING_XML = '<Sesame><Target><name>xx</name><INFO> *** Nothing found *** </INFO></Target></Sesame>'


class FakeResponse:
    def __init__(self, status, text):
        self.status_code, self.text, self.content = status, text, text.encode()


class SesameTests(SimpleTestCase):
    def setUp(self):
        cds._preferred.clear()

    def test_parse_and_mirror(self):
        class Session:
            def __init__(self):
                self.urls = []

            def get(self, url, **kwargs):
                self.urls.append(url)
                return FakeResponse(404, 'down') if 'cds.unistra' in url else FakeResponse(200, SESAME_XML)

        session = Session()
        found = cds.sesame('gam02 And', session=session)
        self.assertEqual(
            (found['main_id'], found['ra'], found['sp_type'], found['aliases']),
            ('* gam02 And', 30.97815845, 'B9.5V+A0V', ['HD 12534', 'Gaia DR3 346231302441905920']),
        )
        self.assertTrue(session.urls[1].startswith('https://vizier.cfa.harvard.edu/viz-bin/nph-sesame/'))
        self.assertTrue(session.urls[1].endswith('?gam02%20And'))

    def test_nothing_found_is_an_answer(self):
        class Session:
            def get(self, url, **kwargs):
                return FakeResponse(200, NOTHING_XML)

        self.assertIsNone(cds.sesame('xx', session=Session()))

    def test_name_lookups_use_sesame_first(self):
        from stars.auxil import query_simbad_object, resolve_simbad_name
        from stars.services.simbad_identifiers import _objectids

        found = {'main_id': '* gam02 And', 'ra': 30.978, 'dec': 42.331, 'sp_type': 'B9.5V', 'aliases': ['HD 12534']}
        with patch.object(cds, 'sesame', return_value=found), \
                patch.object(cds, 'simbad_query', side_effect=AssertionError('SIMBAD TAP not needed')):
            self.assertEqual(query_simbad_object('gam02 And')['main_id'], '* gam02 And')
            self.assertEqual(resolve_simbad_name('gam02 And')['status'], 'unique')
            self.assertEqual(_objectids('gam02 And'), [{'id': '* gam02 And'}, {'id': 'HD 12534'}])

    def test_falls_back_to_simbad_tap(self):
        from stars.auxil import query_simbad_object

        with patch.object(cds, 'sesame', side_effect=cds.CdsUnavailable('down')), \
                patch.object(cds, 'simbad_query', return_value=[{'main_id': 'X', 'ra': 1.0, 'dec': 2.0, 'sp_type': ''}]):
            self.assertEqual(query_simbad_object('X')['main_id'], 'X')
