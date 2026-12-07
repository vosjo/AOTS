"""Data-quality indicators (Gaia RUWE and correlations, TESS crowding) on the star page and in export."""
from django.test import TestCase

from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from stars.api.star_detail import build_star_detail_payload
from stars.auxil import get_params
from stars.models import Project, Star
from stars.services.gaia_import import store_gaia_values


class QualityTests(TestCase):
    def test_astra_values_in_quality_panel(self):
        project = Project.objects.create(name='Quality', description='')
        star_json = {
            'id': 'q-star', 'alias': 'Q Star', 'ra': 1.0, 'dec': 2.0, 'spectra': [],
            'plx': 12.07, 'e_plx': 0.95, 'plx_pmra_corr': 0.2515, 'plx_pmdec_corr': 0.1327, 'pmra_pmdec_corr': 0.1733,
            'tessCrowdsap': 0.005259,
            'photometry': {'sedModels': [{'id': 'sed', 'isBestFit': True, 'ruwe': 6.55}]},
        }
        import_astra_package(project, write_astra_package([star_json], blob_pool=BlobPool()))
        star = Star.objects.get(project=project)
        rows = {r['name']: r for r in build_star_detail_payload(star)['quality']}
        self.assertEqual(set(rows), {'ruwe', 'plx_pmra_corr', 'plx_pmdec_corr', 'pmra_pmdec_corr', 'tess_crowdsap'})
        self.assertTrue(rows['ruwe']['warn'])
        self.assertTrue(rows['tess_crowdsap']['warn'])
        self.assertEqual(rows['tess_crowdsap']['note'], '0.5 % of the TESS aperture flux is from the target')
        names = {row['pinfo'].name for comp in get_params(star.pk) for row in comp['params']}
        self.assertFalse(names & set(rows))

    def test_export_writes_system_astrometry_of_aots_stars(self):
        project = Project.objects.create(name='Quality export', description='')
        star = Star.objects.create(project=project, name='Native', ra=1.0, dec=2.0)
        store_gaia_values(
            star, release='DR4', photometry={}, parallax=(10.0, 0.5), pmra=(31.5, 0.5), pmdec=(-49.3, 0.3),
            correlations={'plx_pmra_corr': -0.126, 'plx_pmdec_corr': 0.299, 'pmra_pmdec_corr': -0.704},
        )
        exported = read_astra_package(export_astra_package(project, [star.pk])).stars[0]
        self.assertEqual((exported['plx'], exported['e_plx']), (10.0, 0.5))
        self.assertEqual(exported['pmra_pmdec_corr'], -0.704)
