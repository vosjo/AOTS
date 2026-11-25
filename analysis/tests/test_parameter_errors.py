import os
import tempfile

import numpy as np
from django.test import SimpleTestCase, TestCase

from analysis.auxil.fileio import read2dict
from analysis.auxil.parameter_derivation import companion_mass, mass_function
from analysis.auxil.process_analyses import create_parameters
from analysis.auxil.read_analyses import get_parameters_special_sedfit
from analysis.auxil.rv_hdf5 import write_rv_curve_v2
from analysis.categories import AnalysisCategory
from analysis.models import Analysis, Parameter
from stars.models import Project, Star


class AsymmetricErrorOrderTests(TestCase):
    """Parameter records are [value, error_l, error_u, unit] on every path."""

    def setUp(self):
        project = Project.objects.create(name='Errors', description='')
        self.star = Star.objects.create(project=project, name='Err Star', ra=1.0, dec=2.0)
        self.analysis = Analysis.objects.create(
            project=project, star=self.star, name='a', category=AnalysisCategory.RV_CURVE,
        )

    def test_generic_hdf5_keeps_lower_and_upper_error(self):
        fd, path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)
        self.addCleanup(os.unlink, path)
        write_rv_curve_v2(path, fits=[{
            'id': 'f', 'is_best_fit': True,
            'parameters': {'k1': (100.0, 4.0, 3.0, 'km/s')},
        }])
        create_parameters(self.analysis, read2dict(path))
        k1 = Parameter.objects.get(analysis=self.analysis, name='k', component=1)
        self.assertEqual((k1.error_l, k1.error_u), (4.0, 3.0))

    def test_sed_confidence_interval_keeps_lower_and_upper_error(self):
        ci = {'teff': 10000.0, 'teff_l': 9900.0, 'teff_u': 10300.0}
        teff = get_parameters_special_sedfit({'results': {'iminimize': {'CI': ci}}})['teff1']
        self.assertEqual(teff[1:3], [100.0, 300.0])


class CompanionMassTests(SimpleTestCase):
    def test_matches_astra_minimum_companion_mass(self):
        # gam02 And best RV fit with ASTRA's SED mass; ASTRA reports 6.4222485 Msol.
        f = mass_function(2.668827886958763, 0.2923555615825025, 142.6641322939057)
        self.assertAlmostEqual(float(companion_mass(f, 13.0)), 6.4222485276, places=8)

    def test_solves_the_mass_function_for_massive_companions(self):
        m1 = np.array([0.5, 1.0, 13.0])
        m2 = companion_mass(np.array([5.0, 0.1, 0.7]), m1)
        np.testing.assert_allclose(m2 ** 3, np.array([5.0, 0.1, 0.7]) * (m1 + m2) ** 2, rtol=1e-10)


class ErrorFormattingTests(SimpleTestCase):
    def test_symmetric_and_asymmetric_display(self):
        from analysis.models.default_values import format_errors, format_value_with_errors

        self.assertEqual(format_value_with_errors(142.66, 4.0, 4.2, 'k'), '142.7 ± 4.1')
        # Rounded to the smaller error: a large upper error keeps the value's precision.
        self.assertEqual(format_value_with_errors(13.0, 10.0, 267.0, 'm'), '13 +267/−10')
        self.assertEqual(format_errors(3.74, 4.28, 'k'), '+4.3/−3.7')


class DerivedErrorPropagationTests(SimpleTestCase):
    @staticmethod
    def _param(value, error_l, error_u):
        from types import SimpleNamespace

        return SimpleNamespace(value=value, error_l=error_l, error_u=error_u)

    def test_asymmetric_input_errors_carry_through(self):
        from analysis.auxil.parameter_derivation import propagate

        value, err_l, err_u = propagate(lambda x: x, {'x': self._param(10.0, 1.0, 3.0)})
        self.assertEqual(value, 10.0)
        self.assertAlmostEqual(err_l, 1.0, delta=0.05)
        self.assertAlmostEqual(err_u, 3.0, delta=0.15)

    def test_unphysical_samples_are_dropped(self):
        from analysis.auxil.parameter_derivation import propagate

        # A broad mass must not produce negative-mass samples.
        _, err_l, _ = propagate(lambda m: m, {'m': self._param(13.0, 10.0, 267.0)}, positive=('m',))
        self.assertLess(err_l, 13.0)

    def test_msini_uses_the_other_components_amplitude(self):
        from analysis.auxil.parameter_derivation import msini, q

        m1 = msini(2.67, 0.29, 142.7, 111.2)
        m2 = msini(2.67, 0.29, 111.2, 142.7)
        self.assertAlmostEqual(m2 / m1, q(142.7, 111.2))

    def test_inclination_quantities(self):
        from analysis.auxil.parameter_derivation import companion_mass, mass_function

        f = mass_function(2.67, 0.29, 142.7)
        self.assertAlmostEqual(float(companion_mass(f, 13.0, np.sin(np.radians(90.0)))),
                               float(companion_mass(f, 13.0)))
        self.assertGreater(float(companion_mass(f, 13.0, np.sin(np.radians(30.0)))),
                           float(companion_mass(f, 13.0)))
