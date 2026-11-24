from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from stars.models import Project

User = get_user_model()


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class AstraImportApiTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Import API', description='')
        self.user = User.objects.create_user(username='importer', password='x')
        self.project.readwrite_users.add(self.user)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _upload(self, content: bytes):
        return self.client.post(
            '/api/interop/astra/import/?async=1',
            {'file': SimpleUploadedFile('pkg.astra', content), 'project': self.project.pk},
            format='multipart',
        )

    def test_failed_import_reports_failure_status(self):
        response = self._upload(b'not an astra package')
        self.assertEqual(response.status_code, 202)

        task_id = response.data['task_id']
        status = self.client.get(f'/api/interop/astra/import/{task_id}/')
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.data['status'], 'FAILURE')
        self.assertIn('bad magic', status.data['error'])

    def test_successful_import_reports_summary(self):
        raw = write_astra_package(
            [{'id': 's1', 'alias': 'API Star', 'ra': 1.0, 'dec': 2.0, 'spectra': []}],
            blob_pool=BlobPool(),
        )
        task_id = self._upload(raw).data['task_id']

        status = self.client.get(f'/api/interop/astra/import/{task_id}/')
        self.assertEqual(status.data['status'], 'SUCCESS')
        result = self.client.get(f'/api/interop/astra/import/{task_id}/result/')
        self.assertEqual(result.data['summary']['created_stars'], 1)
