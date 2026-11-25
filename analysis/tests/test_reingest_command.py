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


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class ReingestSedTests(TestCase):
    def test_isis_sed_parameters_survive_reingest(self):
        from interop.tests.test_sed_export import _write_synthetic_sed_hdf5

        project = Project.objects.create(name='SED reingest', description='')
        star = Star.objects.create(project=project, name='HD 12345', ra=120.5, dec=-15.25)
        fd, path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)
        self.addCleanup(os.unlink, path)
        _write_synthetic_sed_hdf5(path)
        analysis = Analysis.objects.create(
            project=project, star=star, name='SED', category=AnalysisCategory.SED_FIT,
        )
        with open(path, 'rb') as fh:
            analysis.datafile.save('sed.h5', SimpleUploadedFile('sed.h5', fh.read()), save=True)

        call_command('reingest_multi_fit_parameters', stdout=io.StringIO())

        names = set(Parameter.objects.filter(analysis=analysis).values_list('cname', flat=True))
        self.assertTrue({'ebv', 'teff_1', 'logg_1', 'rad_1', 'L_1'} <= names, names)
        rad = Parameter.objects.get(analysis=analysis, name='rad', component=1)
        self.assertAlmostEqual(rad.error_l, 0.3)
