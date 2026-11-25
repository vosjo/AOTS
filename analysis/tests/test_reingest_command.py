import io
import os
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings

from analysis.auxil.rv_hdf5 import write_rv_curve_v2
from analysis.categories import AnalysisCategory
from analysis.models import Analysis, Parameter
from analysis.services import parameter_io
from stars.models import Project, Star


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class ReingestCommandTests(TestCase):
    def setUp(self):
        project = Project.objects.create(name='Reingest', description='')
        star = Star.objects.create(project=project, name='Vega', ra=279.2, dec=38.8)

        self.broken = Analysis.objects.create(
            project=project, star=star, name='rv', category=AnalysisCategory.RV_CURVE,
        )
        self.broken.datafile.save('broken.h5', SimpleUploadedFile('broken.h5', b'x'), save=True)
        parameter_io.create_measurement(
            star=star, name='p', value=1.5, analysis=self.broken, run_after=False,
        )

        fd, path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)
        self.addCleanup(os.unlink, path)
        write_rv_curve_v2(path, fits=[{
            'id': 'f', 'is_best_fit': True, 'parameters': {'k1': (100.0, 4.0, 3.0, 'km/s')},
        }])
        self.good = Analysis.objects.create(
            project=project, star=star, name='good', category=AnalysisCategory.RV_CURVE, fit=True,
        )
        with open(path, 'rb') as fh:
            self.good.datafile.save('good.h5', SimpleUploadedFile('good.h5', fh.read()), save=True)

    def test_broken_file_is_skipped_and_keeps_its_parameters(self):
        out = io.StringIO()
        call_command('reingest_multi_fit_parameters', stdout=out)

        self.assertIn(f'Analysis {self.broken.pk}: skipped', out.getvalue())
        self.assertTrue(Parameter.objects.filter(analysis=self.broken, name='p').exists())
        k1 = Parameter.objects.get(analysis=self.good, name='k', component=1)
        self.assertEqual((k1.error_l, k1.error_u), (4.0, 3.0))
