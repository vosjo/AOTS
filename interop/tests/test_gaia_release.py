"""Gaia release of ASTRA's star values: DR4 (ASTRA 0.12+, gaiaRelease/sourceIdDr3) and DR3 (older packages)."""
from django.test import TestCase

from analysis.models import Parameter
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from observations.models import Photometry
from stars.models import Identifier, Project, Star

DR3_ID = '346231302441905920'
DR4_ID = '346231302441905921'


def _star(**extra):
    return {
        'id': 'gaia-star', 'alias': 'Gaia Star', 'ra': 30.97815845, 'dec': 42.33091142, 'spectra': [],
        'gmag': 4.86, 'e_gmag': 0.01, 'bp': 4.84, 'e_bp': 0.002, 'rp': 4.88, 'e_rp': 0.002,
        'plx': 12.07, 'e_plx': 0.95, 'pmra': 16.6, 'e_pmra': 0.9, 'pmdec': -47.7, 'e_pmdec': 0.9,
        **extra,
    }


def _import(project, star):
    import_astra_package(project, write_astra_package([star], blob_pool=BlobPool()))
    return Star.objects.get(project=project, name='Gaia Star')


class GaiaReleaseTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Gaia release', description='')

    def test_dr4_package(self):
        star = _import(self.project, _star(sourceId=DR4_ID, sourceIdDr3=DR3_ID, gaiaRelease='DR4'))
        self.assertEqual(
            set(Photometry.objects.filter(star=star).values_list('band', flat=True)),
            {'GAIA4.G', 'GAIA4.BP', 'GAIA4.RP'},
        )
        self.assertEqual(Parameter.objects.get(star=star, name='parallax', average=False).parameter_source.name, 'Gaia DR4')
        names = set(star.identifier_set.values_list('name', flat=True))
        self.assertTrue({f'Gaia DR4 {DR4_ID}', f'Gaia DR3 {DR3_ID}'} <= names)

        exported = read_astra_package(export_astra_package(self.project, [star.pk])).stars[0]
        self.assertEqual(
            (exported['sourceId'], exported['sourceIdDr3'], exported['gaiaRelease'], exported['gmag']),
            (DR4_ID, DR3_ID, 'DR4', 4.86),
        )

    def test_older_package_stays_dr3(self):
        star = _import(self.project, _star(sourceId=DR3_ID))
        self.assertEqual(Parameter.objects.get(star=star, name='parallax', average=False).parameter_source.name, 'Gaia DR3')
        self.assertIn(f'Gaia DR3 {DR3_ID}', set(star.identifier_set.values_list('name', flat=True)))
        exported = read_astra_package(export_astra_package(self.project, [star.pk])).stars[0]
        self.assertEqual((exported['sourceId'], exported['gaiaRelease']), (DR3_ID, 'DR3'))

    def test_dr4_package_matches_star_known_by_dr3_id(self):
        existing = Star.objects.create(project=self.project, name='Known', ra=30.97815845, dec=42.33091142)
        Identifier.objects.create(project=self.project, star=existing, name=f'Gaia DR3 {DR3_ID}')
        _batch, result = import_astra_package(
            self.project,
            write_astra_package([_star(sourceId=DR4_ID, sourceIdDr3=DR3_ID, gaiaRelease='DR4', alias='Other name')],
                                blob_pool=BlobPool()),
        )
        self.assertEqual((result.created_stars, result.updated_stars), (0, 1))
        self.assertIn(f'Gaia DR4 {DR4_ID}', set(existing.identifier_set.values_list('name', flat=True)))
