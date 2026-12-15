"""CSV star upload: the Gaia columns are stored under the release the upload names."""
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from analysis.models import Parameter
from stars.models import Project, Star

HEADER = 'main_id,ra,dec,sp_type,parallax,parallax_error,pmra_x,pmra_error,pmdec_x,pmdec_error,phot_g_mean_mag,Jmag'


class CsvUploadTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='CSV', description='')
        self.user = get_user_model().objects.create_user(username='csv', password='x')
        self.project.readwrite_users.add(self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def _upload(self, rows, *, header=HEADER, **fields):
        content = '\n'.join([header, *rows]).encode()
        return self.client.post('/api/systems/stars/bulk-upload/', {
            'project': self.project.pk, 'system': SimpleUploadedFile('stars.csv', content), **fields,
        }, format='multipart')

    def _gaia(self, name):
        star = Star.objects.get(project=self.project, name=name)
        parallax = Parameter.objects.get(star=star, name='parallax', average=False)
        bands = set(star.photometry_set.values_list('band', flat=True))
        return parallax.parameter_source.name, parallax.unit, bands

    def test_release_from_the_upload(self):
        response = self._upload(['S1,10.0,20.0,B5,2.4,0.1,1.0,0.2,3.0,0.1,9.64,8.1'], gaia_release='DR4')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self._gaia('S1'), ('Gaia DR4', 'mas', {'GAIA4.G', '2MASS.J'}))

    def test_row_overrides_and_default_is_dr4(self):
        rows = ['S2,10.0,20.0,B5,2.4,0.1,,,,,9.64,,DR3', 'S3,11.0,21.0,B5,2.4,0.1,,,,,9.64,,']
        self._upload(rows, header=HEADER + ',gaia_release')
        self.assertEqual(self._gaia('S2')[0], 'Gaia DR3')
        self.assertEqual(self._gaia('S3'), ('Gaia DR4', 'mas', {'GAIA4.G'}))

    def test_minimal_columns(self):
        # Only name and position: sp_type, JNAME, astrometry and photometry are optional.
        response = self._upload(['Minimal,12.0,22.0'], header='main_id,ra,dec')
        self.assertEqual(response.status_code, 200, response.data)
        star = Star.objects.get(project=self.project, name='Minimal')
        self.assertEqual(star.classification, '')
        response = self._upload(['Empty cells,13.0,23.0,,,0.5,'], header='main_id,ra,dec,sp_type,JNAME,parallax,parallax_error')
        self.assertEqual(response.status_code, 200, response.data)
        star = Star.objects.get(project=self.project, name='Empty cells')
        self.assertEqual(set(star.identifier_set.values_list('name', flat=True)), {'Empty cells'})
        parallax = Parameter.objects.get(star=star, name='parallax', average=False)
        self.assertEqual((parallax.value, parallax.error_u, parallax.parameter_source.name), (0.5, 0.0, 'Gaia DR4'))

    def test_rejects_unknown_release(self):
        self.assertEqual(self._upload(['S4,10.0,20.0,,,,,,,,,'], gaia_release='DR9').status_code, 400)
