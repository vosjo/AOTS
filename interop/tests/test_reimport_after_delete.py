import tempfile

from django.test import TestCase, override_settings

from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.import_service import import_astra_package
from observations.models import SpecFile, Spectrum
from stars.models import Project, Star


def _package() -> bytes:
    bp = BlobPool()
    wl = [4000.0 + i for i in range(20)]
    star = {
        'id': 'star-del', 'alias': 'Deleted Star', 'ra': 30.0, 'dec': 42.0,
        'spectra': [{
            'id': 'spec-1',
            'instrument': 'Test Echelle',
            'time': {'bjd': 2461282.33, 'exp': 300},
            'b_wl': bp.add_doubles(wl),
            'b_flux': bp.add_doubles([1.0] * len(wl)),
            'fits': [{
                'id': 'spec-fit-1', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 300.0,
                'b_modelWl': bp.add_doubles(wl), 'b_modelFlux': bp.add_doubles([0.99] * len(wl)),
            }],
        }],
    }
    return write_astra_package([star], blob_pool=bp)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class ReimportAfterDeleteTests(TestCase):
    def test_spectra_come_back_after_star_was_deleted(self):
        project = Project.objects.create(name='Re-import after delete', description='')
        import_astra_package(project, _package())
        Star.objects.get(project=project, name='Deleted Star').delete()
        # Deleting the star keeps its spectrum files (by design) without a spectrum.
        self.assertEqual(SpecFile.objects.filter(project=project, spectrum__isnull=True).count(), 1)

        _, result = import_astra_package(project, _package())

        self.assertEqual(result.warnings, [])
        star = Star.objects.get(project=project, name='Deleted Star')
        self.assertEqual(Spectrum.objects.filter(star=star).count(), 1)
        self.assertEqual(Analysis.objects.filter(star=star, category=AnalysisCategory.SPECTRAL_FIT).count(), 1)
        self.assertEqual(SpecFile.objects.filter(project=project).count(), 1)

    def test_attached_duplicates_are_still_rejected(self):
        project = Project.objects.create(name='Duplicate', description='')
        import_astra_package(project, _package())
        _, result = import_astra_package(project, _package())
        self.assertTrue(any('duplicate' in w for w in result.warnings))
        self.assertEqual(SpecFile.objects.filter(project=project).count(), 1)
