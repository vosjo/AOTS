import tempfile

from django.test import TestCase, override_settings

from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from observations.models import Spectrum
from stars.models import Project, Star

EXPOSURES = (2461282.30, 2461282.40, 2461282.50)


def _spectrum(bp: BlobPool, spec_id: str, bjd: float, **extra) -> dict:
    wl = [4000.0 + i for i in range(20)]
    return {
        'id': spec_id, 'instrument': 'Test Echelle', 'time': {'bjd': bjd, 'exp': 300},
        'b_wl': bp.add_doubles(wl), 'b_flux': bp.add_doubles([1.0] * len(wl)), **extra,
    }


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix='aots-test-media-'))
class CoaddSpectraTests(TestCase):
    def setUp(self):
        bp = BlobPool()
        spectra = [_spectrum(bp, f'exp-{i}', bjd) for i, bjd in enumerate(EXPOSURES)]
        # ASTRA dates a co-add at its members' mean: here exactly the middle exposure.
        spectra.append(_spectrum(
            bp, 'coadd-1', sum(EXPOSURES) / 3, derivedKind='coadd', derivedMeta='{}',
            fits=[{'id': 'coadd-fit', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 100.0}],
        ))
        self.project = Project.objects.create(name='Co-adds', description='')
        star = {'id': 's', 'alias': 'Coadd Star', 'ra': 30.0, 'dec': 42.0, 'spectra': spectra}
        _, self.result = import_astra_package(self.project, write_astra_package([star], blob_pool=bp))
        self.star = Star.objects.get(project=self.project, name='Coadd Star')

    def test_coadd_is_a_separate_master_spectrum(self):
        self.assertEqual(self.result.warnings, [])
        spectra = Spectrum.objects.filter(star=self.star)
        self.assertEqual(spectra.count(), 4)
        coadd = spectra.get(master=True)
        self.assertEqual(coadd.instrument, 'Test Echelle (co-add)')
        self.assertEqual(coadd.specfile_set.count(), 1)
        fit = Analysis.objects.get(star=self.star, category=AnalysisCategory.SPECTRAL_FIT)
        self.assertEqual(fit.spectrum_id, coadd.pk)

    def test_export_marks_coadd_again(self):
        spectra = read_astra_package(export_astra_package(self.project, [self.star.pk])).stars[0]['spectra']
        coadds = [s for s in spectra if s.get('derivedKind') == 'coadd']
        self.assertEqual(len(coadds), 1)
        self.assertEqual(coadds[0]['instrument'], 'Test Echelle')
        self.assertTrue(all('time' in s for s in spectra))
