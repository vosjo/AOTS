import os
import tempfile

import numpy as np
from django.test import SimpleTestCase

from analysis.auxil.fileio import read2dict
from analysis.auxil.plot_analyses import plot_rv_curve
from analysis.auxil.rv_hdf5 import get_fit_parameters_dict, get_measurements_table
from analysis.auxil.rv_model import (
    model_time_grid,
    rv_at_phase,
    rv_model,
    rv_orbit_from_parameters,
)
from interop.converters.rv import build_rv_hdf5
from interop.rv_export import derive_astra_phi

ORBIT = {'p': 2.0, 't0': 2458000.0, 'e': 0.0, 'omega': 0.0, 'k1': 50.0, 'k2': 80.0, 'gamma': 5.0}


class RvModelTests(SimpleTestCase):
    def test_circular_orbit_follows_sine(self):
        np.testing.assert_allclose(rv_at_phase(np.array([0.0, 0.25, 0.5]), ORBIT), [5.0, 55.0, 5.0], atol=1e-9)
        # The secondary moves in antiphase with its own amplitude.
        self.assertAlmostEqual(float(rv_at_phase(np.array([0.25]), ORBIT, 2)[0]), 5.0 - 80.0)

    def test_eccentric_orbit_at_periastron(self):
        orbit = dict(ORBIT, e=0.3, omega=40.0)
        w = np.radians(40.0)
        expected = 5.0 + 50.0 * (np.cos(w) + 0.3 * np.cos(w))
        self.assertAlmostEqual(float(rv_model(np.array([orbit['t0']]), orbit)[0]), expected)

    def test_sb1_orbit_has_no_secondary_curve(self):
        self.assertTrue(np.isnan(rv_at_phase(np.array([0.1]), dict(ORBIT, k2=None), 2)).all())

    def test_epoch_recovered_from_astra_phase(self):
        params = {'p': {'value': 2.0}, 'phi': {'value': 0.25}, 'k1': {'value': 50.0}, 'e': {'value': 0.2}}
        orbit = rv_orbit_from_parameters(params, reference_time=2458000.0)
        # Eccentric fits fold with the opposite sign (ASTRA RVFit::phaseSign).
        self.assertAlmostEqual(orbit['t0'], 2458000.5)
        self.assertIsNone(rv_orbit_from_parameters({'p': {'value': 0.0}, 'k1': {'value': 1.0}}))

    def test_time_grid_only_spans_measurements(self):
        grid = model_time_grid(np.array([0.0, 1000.0]), ORBIT, points_per_cycle=10)
        finite = grid[np.isfinite(grid)]
        self.assertLess(finite.size, 40)
        self.assertEqual(int(np.isnan(grid).sum()), 1)


class AstraRvImportTests(SimpleTestCase):
    def _build(self, rv: dict) -> str:
        fd, path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)
        self.addCleanup(os.unlink, path)
        return build_rv_hdf5(rv, star_name='S', ra=0.0, dec=0.0, output_path=path)

    def test_import_converts_phase_to_epoch_and_back(self):
        t_ref, period, t0 = 2458000.0, 3.0, 2458001.2
        for eccentric in (False, True):
            phi = derive_astra_phi(t_ref=t_ref, t0=t0, period=period, eccentric=eccentric)
            rv = {
                'points': [{'rv': 1.0, 'time': {'bjd': t_ref}}, {'rv': 2.0, 'time': {'bjd': t_ref + 5}}],
                'fits': [{
                    'id': 'f', 'K': 30.0, 'period': period, 'phi': phi, 't0': 0,
                    'eccentric': eccentric, 'ecc': 0.2 if eccentric else 0.0,
                }],
            }
            params = get_fit_parameters_dict(read2dict(self._build(rv)), 'f')
            self.assertAlmostEqual(float(params['t0']['value'][0]) % period, t0 % period, places=6)

    def test_import_keeps_systematic_errors_and_flags(self):
        rv = {
            'points': [
                {'rv': 1.0, 'errFormal': 0.0, 'errSys': 20.0, 'time': {'bjd': 2458000.0}},
                {'rv': 2.0, 'errFormal': 0.5, 'flagged': True, 'time': {'bjd': 2458001.0}},
            ],
            # ASTRA writes period 0 for an unset period.
            'fits': [{'id': 'f', 'K': 30.0, 'period': 0.0, 'phi': 0.1}],
        }
        data = read2dict(self._build(rv))
        table = get_measurements_table(data)
        np.testing.assert_allclose(table['err_sys'], [20.0, 0.0])
        np.testing.assert_array_equal(table['flagged'], [False, True])
        params = get_fit_parameters_dict(data, 'f')
        self.assertNotIn('p', params)
        self.assertNotIn('t0', params)

    def test_phase_plot_needs_complete_orbit(self):
        rv = {
            'points': [{'rv': 1.0, 'time': {'bjd': 2458000.0}}, {'rv': 2.0, 'time': {'bjd': 2458001.0}}],
            'fits': [
                {'id': 'full', 'isBestFit': True, 'K': 30.0, 'gamma': 1.0, 'period': 3.0, 'phi': 0.2},
                {'id': 'no-period', 'K': 30.0, 'period': 0.0},
            ],
        }
        path = self._build(rv)
        folded = plot_rv_curve(path, fit_id='full', large=True, folded=True)
        labels = {item.label['value'] for item in folded.legend[0].items}
        self.assertIn('Model', labels)
        self.assertEqual(folded.xaxis[0].axis_label, 'Phase')
        self.assertIsNone(plot_rv_curve(path, fit_id='no-period', large=True, folded=True))
