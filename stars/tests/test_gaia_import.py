from unittest.mock import patch

import numpy as np
from django.test import TestCase
from rest_framework.test import APIClient

from analysis.models import Parameter, ParameterSource
from analysis.services.consensus_defaults import seed_project_consensus_policies
from analysis.services.parameter_consensus import get_consensus_parameter
from observations.models import Photometry
from stars.models import Identifier, Project, Star
from stars.services import gaia_archive
from stars.services.gaia_import import (
    derive_absolute_g_mag,
    derive_bp_rp,
    derive_catalog_parameters,
    import_gaia_for_star,
    store_gaia_values,
)

DR3_ID = '346231302441905920'
DR4_ID = '346231302441905921'   # a source whose id changed in DR4


def _row(source_id=DR4_ID, **overrides):
    row = {
        'source_id': source_id, 'ra': '10.0', 'dec': '20.0',
        'parallax': '5.0', 'parallax_error': '0.05', 'pmra': '100.0', 'pmra_error': '0.1',
        'pmdec': '-50.0', 'pmdec_error': '0.1', 'ruwe': '1.1',
        'pmra_pmdec_corr': '0.1', 'parallax_pmra_corr': '0.2', 'parallax_pmdec_corr': '0.3',
        'phot_g_mean_mag': '10.0', 'phot_g_mean_mag_error': '0.02',
        'phot_bp_mean_mag': '10.5', 'phot_bp_mean_mag_error': '0.03',
        'phot_rp_mean_mag': '9.5', 'phot_rp_mean_mag_error': '0.03',
        'dist': '0.0001',
    }
    row.update({key: str(value) for key, value in overrides.items()})
    return row


class FakeArchive:
    """Answers the ADQL of stars.services.gaia_archive like the ESA archive would."""

    def __init__(self, *, sources=None, links=None):
        self.sources = sources if sources is not None else {DR4_ID: _row()}
        self.links = links if links is not None else [(DR3_ID, DR4_ID)]
        self.queries: list[str] = []

    def __call__(self, adql):
        self.queries.append(adql)
        if 'dr3_neighbourhood' in adql:
            return [
                {'dr3_source_id': dr3, 'source_id': dr4, 'angular_distance': '0.01', 'probable_match': 'true'}
                for dr3, dr4 in self.links if dr3 in adql or dr4 in adql
            ]
        if 'CONTAINS' in adql:
            return list(self.sources.values())
        return [row for sid, row in self.sources.items() if sid in adql]


class GaiaDerivationTests(TestCase):
    def test_derive_bp_rp(self):
        value, error = derive_bp_rp(10.5, 0.03, 9.5, 0.04)
        self.assertAlmostEqual(value, 1.0)
        self.assertAlmostEqual(error, np.sqrt(0.03 ** 2 + 0.04 ** 2))

    def test_derive_absolute_g_mag(self):
        result = derive_absolute_g_mag(10.0, 0.02, 5.0, 0.05)
        self.assertIsNotNone(result)
        value, error = result
        expected = 10.0 + 5.0 * np.log10(5.0) - 10.0
        self.assertAlmostEqual(value, expected)
        self.assertGreater(error, 0)

    def test_derive_absolute_g_mag_skips_bad_parallax(self):
        self.assertIsNone(derive_absolute_g_mag(10.0, 0.02, -1.0, 0.05))
        self.assertIsNone(derive_absolute_g_mag(10.0, 0.02, 5.0, 0.2))

    def test_derive_catalog_parameters(self):
        derived = derive_catalog_parameters(
            gmag=10.0,
            gmag_err=0.02,
            bpmag=10.5,
            bpmag_err=0.03,
            rpmag=9.5,
            rpmag_err=0.03,
            parallax_mas=5.0,
            parallax_err_mas=0.05,
        )
        self.assertIn('mag', derived)
        self.assertIn('bp_rp', derived)
        self.assertIn('absolute_g_mag', derived)


class GaiaImportServiceTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Gaia', description='')
        seed_project_consensus_policies(self.project)
        self.star = Star.objects.create(name='Gaia star', project=self.project, ra=10.0, dec=20.0)

    def test_cone_search_stores_dr4_values(self):
        archive = FakeArchive()
        result = import_gaia_for_star(self.star, query=archive)
        self.assertEqual(result.status, 'ok')
        self.assertIn(DR4_ID, result.message)
        source = ParameterSource.objects.get(project=self.project, name='Gaia DR4')
        params = {p.name: p for p in Parameter.objects.filter(star=self.star, parameter_source=source)}
        self.assertEqual(set(params), {
            'parallax', 'pmra', 'pmdec', 'ruwe', 'mag', 'bp_rp', 'absolute_g_mag',
            'plx_pmra_corr', 'plx_pmdec_corr', 'pmra_pmdec_corr',
        })
        self.assertAlmostEqual(params['plx_pmdec_corr'].value, 0.3)
        self.assertAlmostEqual(params['bp_rp'].value, 1.0)
        bands = set(Photometry.objects.filter(star=self.star).values_list('band', flat=True))
        self.assertEqual(bands, {'GAIA4.G', 'GAIA4.BP', 'GAIA4.RP'})
        names = set(self.star.identifier_set.values_list('name', flat=True))
        self.assertEqual(names, {f'Gaia DR4 {DR4_ID}', f'Gaia DR3 {DR3_ID}'})
        self.assertIsNotNone(get_consensus_parameter(self.star, 'parallax', 0))

    def test_known_dr3_id_is_mapped_to_dr4(self):
        Identifier.objects.create(project=self.project, star=self.star, name=f'Gaia DR3 {DR3_ID}')
        archive = FakeArchive()
        result = import_gaia_for_star(self.star, query=archive)
        self.assertEqual(result.status, 'ok')
        self.assertFalse(any('CONTAINS' in q for q in archive.queries))   # no cone search
        self.assertTrue(any(f'source_id IN ({DR4_ID})' in q for q in archive.queries))

    def test_unchanged_id_without_neighbourhood_link(self):
        Identifier.objects.create(project=self.project, star=self.star, name=DR3_ID)   # bare, older ASTRA import
        archive = FakeArchive(sources={DR3_ID: _row(DR3_ID)}, links=[])
        self.assertEqual(import_gaia_for_star(self.star, query=archive).status, 'ok')
        # The bare alias is replaced by its designation.
        names = set(self.star.identifier_set.values_list('name', flat=True))
        self.assertEqual(names, {f'Gaia DR4 {DR3_ID}'})

    def test_no_match(self):
        result = import_gaia_for_star(self.star, query=FakeArchive(sources={}))
        self.assertEqual(result.status, 'no_match')
        self.assertEqual(Photometry.objects.filter(star=self.star).count(), 0)

    def test_archive_busy_is_reported(self):
        def busy(_adql):
            raise gaia_archive.GaiaArchiveBusy('The ESA Gaia archive is busy')

        result = import_gaia_for_star(self.star, query=busy)
        self.assertEqual((result.status, result.message), ('error', 'The ESA Gaia archive is busy'))

    def test_dr4_takes_priority_over_dr3_in_consensus(self):
        store_gaia_values(self.star, release='DR3', photometry={}, parallax=(4.0, 0.05))
        import_gaia_for_star(self.star, query=FakeArchive())
        self.assertAlmostEqual(get_consensus_parameter(self.star, 'parallax', 0).value, 5.0)
        # DR3 values are kept under their own source.
        self.assertTrue(Parameter.objects.filter(star=self.star, parameter_source__name='Gaia DR3').exists())

    def test_refetch_replaces_dr4_values(self):
        import_gaia_for_star(self.star, query=FakeArchive())
        import_gaia_for_star(self.star, query=FakeArchive(sources={DR4_ID: _row(parallax=6.0)}))
        parallaxes = Parameter.objects.filter(star=self.star, name='parallax', parameter_source__name='Gaia DR4')
        self.assertEqual([p.value for p in parallaxes], [6.0])
        self.assertEqual(Photometry.objects.filter(star=self.star, band='GAIA4.G').count(), 1)


class GaiaArchiveClientTests(TestCase):
    def test_retries_after_429(self):
        class Response:
            def __init__(self, status, text='', headers=None):
                self.status_code, self.text, self.headers = status, text, headers or {}

        class Session:
            def __init__(self):
                self.replies = [Response(429, headers={'Retry-After': '3'}), Response(200, 'source_id\n42\n')]

            def post(self, *args, **kwargs):
                return self.replies.pop(0)

        waits = []
        rows = gaia_archive.run_query('SELECT 1', session=Session(), sleep=waits.append)
        self.assertEqual((rows, waits), ([{'source_id': '42'}], [3.0]))

    def test_gives_up_when_busy(self):
        class Session:
            def post(self, *args, **kwargs):
                return type('R', (), {'status_code': 429, 'text': '', 'headers': {}})()

        with self.assertRaises(gaia_archive.GaiaArchiveBusy):
            gaia_archive.run_query('SELECT 1', session=Session(), sleep=lambda _s: None)


class GaiaImportApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Gaia API', description='')
        self.star = Star.objects.create(name='API star', project=self.project, ra=10.0, dec=20.0)
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_user(username='gaiauser', password='pass')
        self.project.readwrite_users.add(self.user)
        self.client = APIClient()

    @patch('stars.services.gaia_archive.run_query', new_callable=FakeArchive)
    def test_fetch_gaia_requires_auth(self, _archive):
        response = self.client.post(f'/api/systems/stars/{self.star.pk}/gaia/fetch/')
        self.assertEqual(response.status_code, 403)

    @patch('stars.services.gaia_archive.run_query', new_callable=FakeArchive)
    def test_fetch_gaia_success(self, _archive):
        self.client.force_authenticate(user=self.user)
        response = self.client.post(f'/api/systems/stars/{self.star.pk}/gaia/fetch/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')


class PrefetchedArchiveTests(TestCase):
    def test_bulk_lookups_are_batched(self):
        project = Project.objects.create(name='Bulk', description='')
        stars = []
        for i, dr3 in enumerate((DR3_ID, '111111111111111111')):
            star = Star.objects.create(name=f'S{i}', project=project, ra=10.0 + i, dec=20.0)
            Identifier.objects.create(project=project, star=star, name=f'Gaia DR3 {dr3}')
            stars.append(star)
        archive = FakeArchive(
            sources={DR4_ID: _row(DR4_ID), '111111111111111111': _row('111111111111111111')},
        )
        prefetched = gaia_archive.PrefetchedArchive([DR3_ID, '111111111111111111'], query=archive)
        self.assertEqual(len(archive.queries), 2)   # one neighbourhood, one gaia_source query
        for star in stars:
            self.assertEqual(import_gaia_for_star(star, query=prefetched).status, 'ok')
        self.assertEqual(len(archive.queries), 2)   # answered from the prefetch
        self.assertIn(f'Gaia DR4 {DR4_ID}', set(stars[0].identifier_set.values_list('name', flat=True)))


class GaiaArchiveAnswerTests(TestCase):
    """Answers with status 200 that are not a CSV table are archive errors, not crashes."""

    class Session:
        def __init__(self, *replies):
            self.replies = list(replies)

        def post(self, *args, **kwargs):
            status, text, ctype = self.replies.pop(0)
            return type('R', (), {'status_code': status, 'text': text, 'headers': {'Content-Type': ctype}})()

    def test_html_page_is_an_archive_error(self):
        session = self.Session((200, '<html><body>Maintenance, "back soon</body></html>', 'text/html'))
        with self.assertRaises(gaia_archive.GaiaArchiveError) as ctx:
            gaia_archive.run_query('SELECT 1', session=session, sleep=lambda _s: None)
        self.assertIn('unexpected answer', str(ctx.exception))

    def test_queue_full_page_with_status_200_is_retried(self):
        page = '<html>User (anonymous) has reached the maximum number of jobs allowed per user in the queue</html>'
        session = self.Session((200, page, 'text/html'), (200, 'source_id\n42\n', 'text/csv'))
        waits = []
        self.assertEqual(gaia_archive.run_query('SELECT 1', session=session, sleep=waits.append), [{'source_id': '42'}])
        self.assertEqual(waits, [gaia_archive.THROTTLED_WAIT_S])

    def test_oversized_field_is_an_archive_error(self):
        text = 'source_id,note\n42,"' + 'x' * 200_000 + '\n'
        with self.assertRaises(gaia_archive.GaiaArchiveError) as ctx:
            gaia_archive.run_query('SELECT 1', session=self.Session((200, text, 'text/csv')), sleep=lambda _s: None)
        self.assertIn('unreadable table', str(ctx.exception))

    def test_star_fetch_reports_it(self):
        project = Project.objects.create(name='Archive answers', description='')
        star = Star.objects.create(project=project, name='S', ra=1.0, dec=2.0)

        def query(_adql):
            raise gaia_archive.GaiaArchiveError('ESA Gaia archive sent an unexpected answer (no CSV table); please try again later.')

        result = import_gaia_for_star(star, query=query)
        self.assertEqual(result.status, 'error')
        self.assertIn('unexpected answer', result.message)
