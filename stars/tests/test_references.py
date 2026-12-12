"""Star references: SIMBAD bibliography (with mirror fallback), add and remove."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from stars.models import Identifier, Project, Star, StarReference
from stars.services import references
from stars.services.references import SimbadUnavailable, fetch_simbad_references, simbad_tap


class Response:
    def __init__(self, status, text=''):
        self.status_code, self.text = status, text


class SimbadTests(TestCase):
    def setUp(self):
        from stars.services import cds

        cds._preferred.clear()
        self.project = Project.objects.create(name='Refs', description='')
        self.star = Star.objects.create(project=self.project, name='My Star', ra=1.0, dec=2.0)

    def test_mirror_fallback(self):
        class Session:
            def __init__(self):
                self.urls = []

            def post(self, url, **kwargs):
                self.urls.append(url)
                if 'cds.unistra' in url:
                    return Response(404, 'Page unavailable')
                return Response(200, 'bibcode\n2024A&A...686A.164W\n')

        session = Session()
        self.assertEqual(simbad_tap('SELECT 1', session=session), [{'bibcode': '2024A&A...686A.164W'}])
        self.assertEqual(len(session.urls), 2)

    def test_all_mirrors_down(self):
        class Session:
            def post(self, url, **kwargs):
                return Response(503)

        with self.assertRaises(SimbadUnavailable):
            simbad_tap('SELECT 1', session=Session())

    def test_fetch_tries_aliases(self):
        Identifier.objects.create(project=self.project, star=self.star, name='Gaia DR3 123456789012345678')
        asked = []

        def query(adql):
            asked.append(adql)
            if 'Gaia DR3' in adql:
                return [{'bibcode': '2018A&A...620A.172Z'}, {'bibcode': '2024A&A...686A.164W'}]
            return []

        result = fetch_simbad_references(self.star, query=query)
        self.assertEqual((result['status'], result['added']), ('ok', 2))
        self.assertIn("ident.id = 'My Star'", asked[0])
        self.assertEqual(set(self.star.references.values_list('source', flat=True)), {'SIMBAD'})
        # A second fetch adds nothing new.
        self.assertEqual(fetch_simbad_references(self.star, query=query)['added'], 0)

    def test_quotes_in_names_are_escaped(self):
        asked = []
        self.star.name = "O'Brien's star"
        fetch_simbad_references(self.star, query=lambda adql: asked.append(adql) or [])
        self.assertIn("ident.id = 'O''Brien''s star'", asked[0])


class ReferenceApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Refs API', description='')
        self.star = Star.objects.create(project=self.project, name='Ref Star', ra=1.0, dec=2.0)
        self.user = get_user_model().objects.create_user(username='refs', password='x')
        self.project.readwrite_users.add(self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.base = f'/api/systems/stars/{self.star.pk}/references/'

    def test_add_and_delete(self):
        response = self.client.post(self.base, {'bibcode': '2024A&A...686A.164W'}, format='json')
        self.assertEqual(response.status_code, 200)
        ref = response.data['references'][0]
        self.assertEqual((ref['text'], ref['source']), ('A&A 686, A164 (2024)', 'manual'))
        response = self.client.delete(f'{self.base}{ref["pk"]}/')
        self.assertEqual((response.status_code, response.data['references']), (200, []))

    def test_rejects_bad_bibcode(self):
        for bad in ('', 'two words', 'x' * 40):
            self.assertEqual(self.client.post(self.base, {'bibcode': bad}, format='json').status_code, 400)

    def test_simbad_endpoint(self):
        with patch.object(references, 'simbad_tap', return_value=[{'bibcode': '2017ApJ...844..103T'}]):
            response = self.client.post(f'{self.base}simbad/')
        self.assertEqual((response.status_code, response.data['added']), (200, 1))
        with patch.object(references, 'simbad_tap', side_effect=SimbadUnavailable('down')):
            response = self.client.post(f'{self.base}simbad/')
        self.assertEqual((response.status_code, response.data['detail']), (502, 'down'))

    def test_read_only_users_cannot_edit(self):
        other = get_user_model().objects.create_user(username='reader', password='x')
        client = APIClient()
        client.force_authenticate(other)
        self.assertIn(client.post(self.base, {'bibcode': '2024A&A...686A.164W'}, format='json').status_code, (403, 404))
        self.assertFalse(StarReference.objects.exists())
