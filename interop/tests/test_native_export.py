"""Kinematics, element abundances and track values of stars not imported from ASTRA go to ASTRA."""
from django.test import TestCase

from analysis.models.parameter_source import ParameterSource
from analysis.services import parameter_io
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from stars.models import Project, Star


class NativeExportTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Native export', description='')
        self.star = Star.objects.create(project=self.project, name='Native', ra=1.0, dec=2.0)
        self.source = ParameterSource.objects.create(project=self.project, name='Literature')

    def _add(self, name, value, err_l, err_u, unit, component=0, **flags):
        parameter_io.create_measurement(
            star=self.star, name=name, component=component, value=value, error_l=err_l, error_u=err_u,
            unit=unit, parameter_source=self.source, **flags,
        )

    def _export(self):
        return read_astra_package(export_astra_package(self.project, [self.star.pk])).stars[0]

    def test_values_are_written(self):
        self._add('gal_u', -2.0, 1.9, 1.9, 'km/s')
        self._add('gal_w', -14.1, 1.8, 1.3, 'km/s')
        self._add('p_halo', 0.0, 0.01, 0.01, '')
        self._add('ab_fe', -4.04, 0.1, 0.1, 'dex', component=1)
        self._add('ab_si', -6.0, 0.0, 0.0, 'dex', component=1, limit=-1)
        self._add('ab_c', -4.84, 0.0, 0.0, 'dex', component=1, fixed=True)
        self._add('m_track', 0.47, 0.02, 0.02, 'solMass', component=1)
        self._add('age', 65.0, 15.0, 25.0, 'Myr', component=1)
        star = self._export()
        self.assertEqual((star['galU'], star['galEU']), (-2.0, 1.9))
        self.assertNotIn('galEUUp', star)
        self.assertEqual((star['galW'], star['galEWUp'], star['galEWDown']), (-14.1, 1.3, 1.8))
        self.assertEqual(star['galPHalo'], 0.0)
        self.assertEqual((star['abund_fe'], star['e_abund_fe'], star['abund_fe_limit']), (-4.04, 0.1, 0))
        self.assertEqual(star['abund_si_limit'], -1)
        self.assertNotIn('abund_c', star)
        trk = star['trk']
        self.assertEqual((trk['fitId'], trk['family']), (f'aots-{self.star.pk}', 'AOTS'))
        self.assertEqual(trk['values']['mass'], [0.47, 0.02, None, None])
        self.assertEqual(trk['values']['age'], [65.0, 20.0, 25.0, 15.0])

    def test_round_trip_through_aots_import(self):
        self._add('gal_v', -14.2, 2.0, 2.0, 'km/s')
        self._add('ab_fe', -4.04, 0.1, 0.1, 'dex', component=1)
        self._add('age', 65.0, 15.0, 25.0, 'Myr', component=1)
        package = export_astra_package(self.project, [self.star.pk])
        other = Project.objects.create(name='Re-import', description='')
        import_astra_package(other, package)
        values = {
            (p.name, p.component): (p.value, p.error_l, p.error_u)
            for p in Star.objects.get(project=other).parameter_set.filter(average=False)
        }
        self.assertEqual(values[('gal_v', 0)], (-14.2, 2.0, 2.0))
        self.assertEqual(values[('ab_fe', 1)], (-4.04, 0.1, 0.1))
        self.assertEqual(values[('age', 1)], (65.0, 15.0, 25.0))

    def test_astra_stars_keep_their_original(self):
        star_json = {'id': 'ast', 'alias': 'From ASTRA', 'ra': 100.0, 'dec': -20.0, 'spectra': [], 'galU': -2.0, 'galEU': 1.9}
        import_astra_package(self.project, write_astra_package([star_json], blob_pool=BlobPool()))
        astra_star = Star.objects.get(project=self.project, name='From ASTRA')
        exported = read_astra_package(export_astra_package(self.project, [astra_star.pk])).stars[0]
        self.assertEqual((exported['galU'], exported['galEU']), (-2.0, 1.9))
        self.assertNotIn('galEUUp', exported)
