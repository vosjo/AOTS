import os
import tempfile

import numpy as np
from django.test import SimpleTestCase, TestCase

from analysis.auxil.fileio import read2dict
from analysis.auxil.multi_fit_hdf5 import append_fit, get_fit_parameters_dict, list_fits
from analysis.auxil.plot_analyses import plot_rv_curve
from analysis.auxil.read_analyses import get_parameters_generic
from analysis.auxil.rv_hdf5 import get_measurements_table
from analysis.categories import AnalysisCategory
from analysis.models import Analysis
from analysis.services.fit_contribution import contribute_to_parent, extract_contributor_fit
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool, BlobReader
from interop.converters.rv import build_rv_hdf5
from interop.converters.spectral_fit import build_spectral_fit_hdf5
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from interop.rv_export import rv_fits_from_data, rv_points_from_data
from interop.spectral_export import spectral_fits_from_data
from stars.models import Project, Star

SB2_RV = {
    'id': 'rv-sb2',
    'points': [
        {'rv': 40.0, 'errFormal': 1.0, 'component': 1, 'time': {'bjd': 2458000.0}},
        {'rv': -60.0, 'errFormal': 2.0, 'component': 2, 'time': {'bjd': 2458000.0}},
        {'rv': -30.0, 'errFormal': 1.0, 'component': 1, 'time': {'bjd': 2458002.5}},
        {'rv': 50.0, 'errFormal': 2.0, 'component': 2, 'time': {'bjd': 2458002.5}},
    ],
    'fits': [
        {
            'id': 'fit-sb2', 'isBestFit': True, 'method': 'SB2',
            'K': 45.0, 'KErr': 1.0, 'K2': 60.0, 'K2Err': 2.0,
            'gamma': 5.0, 'period': 5.0, 'phi': 0.1, 'eccentric': False,
        },
        # ASTRA writes K2 = null for every SB1 fit.
        {'id': 'fit-sb1', 'isBestFit': False, 'K': 44.0, 'K2': None, 'gamma': 5.0, 'period': 5.0},
    ],
}


def _two_component_fit(bp: BlobPool, wl: np.ndarray) -> dict:
    return {
        'id': 'spec-fit-2c',
        'isBestFit': True,
        'nComp': 2,
        'teff': 30000.0, 'teffErr': 500.0, 'teffErrUp': 800.0, 'teffErrDown': 400.0,
        'logg': 5.6, 'loggErr': 0.1,
        'he': -2.0, 'heErr': 0.2,
        'vsini': None,
        'teff2': 6000.0, 'teff2Err': 200.0,
        'logg2': 4.3, 'logg2Err': 0.2,
        'rv2': 12.0, 'rv2Err': 3.0,
        'he2': None,
        'surRatio': 0.8, 'surRatioErr': 0.05,
        'b_modelWl': bp.add_doubles(list(wl)),
        'b_modelFlux': bp.add_doubles([1.0] * len(wl)),
        'b_rebinFlux': bp.add_doubles([1.01] * len(wl)),
        'b_rebinSig': bp.add_doubles([0.02] * len(wl)),
        'b_modelC1': bp.add_doubles([0.9] * len(wl)),
        'b_modelC2': bp.add_doubles([0.8] * len(wl)),
        'b_lightC1': bp.add_doubles([0.7] * len(wl)),
    }


class TempFileMixin:
    def _tmp_path(self) -> str:
        fd, path = tempfile.mkstemp(suffix='.h5')
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        return path


class Sb2RvTests(TempFileMixin, SimpleTestCase):
    def test_import_keeps_component_column_and_k2(self):
        path = build_rv_hdf5(SB2_RV, star_name='SB2', ra=0.0, dec=0.0, output_path=self._tmp_path())
        data = read2dict(path)

        mtable = get_measurements_table(data)
        np.testing.assert_array_equal(mtable['component'], [1, 2, 1, 2])

        sb2 = get_fit_parameters_dict(data, 'fit-sb2')
        self.assertIn('k1', sb2)
        self.assertIn('k2', sb2)
        self.assertAlmostEqual(float(sb2['k2']['value'][0]), 60.0)
        self.assertNotIn('k2', get_fit_parameters_dict(data, 'fit-sb1'))

    def test_sb1_import_has_no_component_column(self):
        sb1 = {
            'points': [{'rv': 1.0, 'errFormal': 0.5, 'time': {'bjd': 2458000.0}}],
            'fits': [{'id': 'f', 'K': 10.0, 'K2': None, 'period': 2.0}],
        }
        path = build_rv_hdf5(sb1, star_name='SB1', ra=0.0, dec=0.0, output_path=self._tmp_path())
        self.assertNotIn('component', get_measurements_table(read2dict(path)))

    def test_export_writes_component_and_k2(self):
        path = build_rv_hdf5(SB2_RV, star_name='SB2', ra=0.0, dec=0.0, output_path=self._tmp_path())
        data = read2dict(path)

        points = rv_points_from_data(data, hdf5_path=path)
        self.assertEqual([p['component'] for p in points], [1, 2, 1, 2])

        fits = {f['id']: f for f in rv_fits_from_data(data, hdf5_path=path)}
        self.assertAlmostEqual(fits['fit-sb2']['K2'], 60.0)
        self.assertAlmostEqual(fits['fit-sb2']['K2Err'], 2.0)
        self.assertNotIn('K2', fits['fit-sb1'])

    def test_plot_splits_components(self):
        path = build_rv_hdf5(SB2_RV, star_name='SB2', ra=0.0, dec=0.0, output_path=self._tmp_path())
        fig = plot_rv_curve(path)
        labels = {item.label['value'] for item in fig.legend[0].items}
        self.assertTrue({'Primary', 'Secondary'} <= labels)


class TwoComponentSpectralFitTests(TempFileMixin, SimpleTestCase):
    def _build(self, fit: dict, bp: BlobPool) -> str:
        reader = BlobReader(bp.bytes, bp.directory)
        return build_spectral_fit_hdf5(
            fit, reader, star_name='Binary', ra=0.0, dec=0.0, output_path=self._tmp_path(),
        )

    def test_import_component_parameters_and_models(self):
        bp = BlobPool()
        wl = np.linspace(4000.0, 5000.0, 50)
        path = self._build(_two_component_fit(bp, wl), bp)
        data = read2dict(path)

        params = get_fit_parameters_dict(data, 'spec-fit-2c')
        self.assertTrue({'teff1', 'teff2', 'logg1', 'logg2', 'he1', 'rv2', 'surface_ratio'} <= set(params))
        self.assertNotIn('teff', params)
        # Unset (null) values must not turn into zeros.
        self.assertNotIn('vsini1', params)
        self.assertNotIn('he2', params)
        self.assertAlmostEqual(float(params['teff1']['err_u'][0]), 800.0)

        model = data['FITS']['spec-fit-2c']['MODEL']
        self.assertTrue({'model', 'component_1', 'component_2', 'light_fraction_1'} <= set(model))

    def test_parameters_reach_database_with_components(self):
        bp = BlobPool()
        path = self._build(_two_component_fit(bp, np.linspace(4000.0, 5000.0, 10)), bp)
        stored = get_parameters_generic(read2dict(path))
        self.assertTrue({'teff1', 'teff2', 'logg1', 'logg2'} <= set(stored))

    def test_single_component_names_unchanged(self):
        bp = BlobPool()
        fit = {'id': 'one', 'teff': 20000.0, 'teffErr': 300.0, 'nComp': 1, 'teff2': None, 'he': None}
        params = get_fit_parameters_dict(read2dict(self._build(fit, bp)), 'one')
        self.assertEqual(set(params), {'teff'})

    def test_roundtrip_through_container_merge(self):
        bp = BlobPool()
        wl = np.linspace(4000.0, 5000.0, 30)
        container = self._build({'id': 'one', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 300.0}, bp)
        two_comp = self._build(_two_component_fit(bp, wl), bp)
        append_fit(container, extract_contributor_fit(two_comp, external_id='spec-fit-2c'))

        out_bp = BlobPool()
        entries = spectral_fits_from_data(
            read2dict(container), out_bp, legacy_id='unused', legacy_is_best=False,
        )
        by_id = {e['id']: e for e in entries}
        self.assertEqual(by_id['one']['nComp'], 1)
        self.assertAlmostEqual(by_id['one']['teff'], 20000.0)

        entry = by_id['spec-fit-2c']
        self.assertEqual(entry['nComp'], 2)
        self.assertAlmostEqual(entry['teff'], 30000.0)
        self.assertAlmostEqual(entry['teffErrUp'], 800.0)
        self.assertAlmostEqual(entry['teff2'], 6000.0)
        self.assertAlmostEqual(entry['teff2Err'], 200.0)
        self.assertNotIn('teff2ErrUp', entry)
        self.assertAlmostEqual(entry['surRatio'], 0.8)

        reader = BlobReader(out_bp.bytes, out_bp.directory)
        self.assertEqual(len(reader.get_doubles(entry['b_modelWl'])), len(wl))
        self.assertEqual(reader.get_doubles(entry['b_modelC2'])[0], 0.8)
        self.assertEqual(reader.get_doubles(entry['b_lightC1'])[0], 0.7)


class Sb2PackageRoundtripTests(TestCase):
    def test_import_and_export_sb2_package(self):
        project = Project.objects.create(name='SB2 roundtrip', description='')
        stars = [{'id': 'star-sb2', 'alias': 'SB2 Star', 'ra': 15.0, 'dec': -10.0, 'rv': SB2_RV}]
        import_astra_package(project, write_astra_package(stars, blob_pool=BlobPool()))

        star = Star.objects.get(project=project, name='SB2 Star')
        analysis = Analysis.objects.get(star=star, category=AnalysisCategory.RV_CURVE)
        self.assertEqual(len(list_fits(analysis.get_data(), category='rv_curve')), 2)

        rv = read_astra_package(export_astra_package(project, [star.pk])).stars[0]['rv']
        self.assertEqual(sorted(p['component'] for p in rv['points']), [1, 1, 2, 2])
        sb2 = next(f for f in rv['fits'] if f['id'] == 'fit-sb2')
        self.assertAlmostEqual(sb2['K2'], 60.0)

    def test_reimport_skips_existing_fits_with_warning(self):
        project = Project.objects.create(name='Re-import', description='')
        raw = write_astra_package(
            [{'id': 'star-re', 'alias': 'Re Star', 'ra': 15.0, 'dec': -10.0, 'rv': SB2_RV}],
            blob_pool=BlobPool(),
        )
        import_astra_package(project, raw)
        batch, result = import_astra_package(project, raw)

        self.assertEqual(batch.status, 'completed')
        self.assertEqual(result.created_analyses, 0)
        self.assertTrue(any('already imported' in w for w in result.warnings))
        analysis = Analysis.objects.get(project=project, category=AnalysisCategory.RV_CURVE)
        self.assertEqual(len(list_fits(analysis.get_data(), category='rv_curve')), 2)

    def test_second_fit_without_user_joins_existing_container(self):
        # ASTRA imports contribute without a user; the second fit for the same
        # parent goes through contribute_fit() instead of creating a container.
        project = Project.objects.create(name='Container merge', description='')
        star = Star.objects.create(project=project, name='Merge Star', ra=1.0, dec=2.0)
        paths = []
        for fit_id, best in (('first', False), ('second', True)):
            fd, path = tempfile.mkstemp(suffix='.h5')
            os.close(fd)
            self.addCleanup(os.unlink, path)
            rv = {'points': SB2_RV['points'], 'fits': [{'id': fit_id, 'K': 40.0, 'period': 5.0}]}
            paths.append((build_rv_hdf5(rv, star_name='Merge Star', ra=1.0, dec=2.0, output_path=path), best))

        for path, best in paths:
            container, _ = contribute_to_parent(
                project=project, category=AnalysisCategory.RV_CURVE, user=None,
                upload_path=path, star=star, set_as_best=best, skip_permissions=True,
            )
        fit_ids = {f['id'] for f in list_fits(container.get_data(), category='rv_curve')}
        self.assertEqual(fit_ids, {'first', 'second'})


class SummaryParameterTests(TestCase):
    def test_summary_values_with_errors_replace_previous_import(self):
        from analysis.models import Parameter

        project = Project.objects.create(name='Summary', description='')
        astra_star = {
            'id': 'sum', 'alias': 'Sum Star', 'ra': 1.0, 'dec': 2.0, 'spectra': [],
            'teff': 10000.0, 'e_teff': 20.0,
            'sedMass1': 13.0, 'sedEMass1': 138.5, 'sedEMass1Up': 267.0, 'sedEMass1Down': 10.0,
        }
        raw = write_astra_package([astra_star], blob_pool=BlobPool())
        import_astra_package(project, raw)
        import_astra_package(project, raw)

        star = Star.objects.get(project=project, name='Sum Star')
        imported = Parameter.objects.filter(star=star, parameter_source__name='ASTRA import')
        mass = imported.get(name='m', component=1)
        self.assertEqual((mass.error_l, mass.error_u, mass.unit), (10.0, 267.0, 'solMass'))
        self.assertEqual(imported.get(name='teff', component=1).error_u, 20.0)


class InclinationDerivedTests(TestCase):
    def test_inclination_and_mass_enable_true_masses(self):
        from analysis.models import DerivedParameter

        project = Project.objects.create(name='Inclination', description='')
        rv = {
            'points': SB2_RV['points'],
            'fits': [{
                'id': 'sb2', 'isBestFit': True, 'K': 45.0, 'KErr': 1.0, 'K2': 60.0, 'K2Err': 2.0,
                'gamma': 5.0, 'period': 5.0, 'periodErr': 0.01, 'phi': 0.1, 'ecc': 0.1, 'eccErr': 0.02,
            }],
        }
        star = {
            'id': 'incl', 'alias': 'Incl Star', 'ra': 15.0, 'dec': -10.0, 'rv': rv,
            'sedMass1': 1.2, 'sedEMass1': 0.2, 'sedEMass1Up': 0.4, 'sedEMass1Down': 0.1,
            'photIncl': 60.0, 'photEIncl': 2.0,
        }
        import_astra_package(project, write_astra_package([star], blob_pool=BlobPool()))

        derived = {
            (d.name, d.component): d
            for d in DerivedParameter.objects.filter(star__name='Incl Star', average=True)
        }
        for key in (('q', 0), ('msini', 1), ('msini', 2), ('mmin', 2), ('mcomp', 2),
                    ('mdyn', 1), ('mdyn', 2), ('a', 0)):
            self.assertIn(key, derived)
        sin3 = np.sin(np.radians(60.0)) ** 3
        self.assertAlmostEqual(derived[('mdyn', 1)].value, derived[('msini', 1)].value / sin3, places=6)
        # The skewed SED mass error makes the companion mass error asymmetric.
        mmin = derived[('mmin', 2)]
        self.assertGreater(mmin.error_u, 1.2 * mmin.error_l)
