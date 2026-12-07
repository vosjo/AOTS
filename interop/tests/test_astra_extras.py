"""ASTRA values beyond the core fit parameters: rotation, He, RV statistics, SED and LC extras."""
import numpy as np
from django.test import TestCase

from analysis.auxil.rv_hdf5 import rv_measurement_statistics
from analysis.categories import AnalysisCategory
from analysis.models import Parameter
from analysis.services.parameter_consensus import consensus_queryset
from analysis.services.parameter_names import resolve_ingest_parameter_name
from interop.astra_package import read_astra_package, write_astra_package
from interop.blob_pool import BlobPool
from interop.export_service import export_astra_package
from interop.import_service import import_astra_package
from interop.originals import spectrum_provenance
from observations.models import Spectrum
from stars.models import Project, Star

WL = [4000.0 + i for i in range(20)]


def _time(bjd: float) -> dict:
    return {'bjd': bjd, 'scale': 'BJD', 'val': bjd}


def _package() -> bytes:
    bp = BlobPool()
    star = {
        'id': 'x-star', 'alias': 'Extras Star', 'ra': 30.0, 'dec': 42.0, 'he': -1.0,
        'spectra': [{
            'id': 'x-spec', 'instrument': 'LAMOST', 'file': '/data/lamost.fits', 'modeKey': 'LRS',
            'origin': 'LAMOST', 'originId': 'obsid:123', 'isCoadd': False,
            'originMeta': '{"snr": 85.5, "release": "DR10", "seams": [[1, 2, 3]]}',
            'time': _time(2461282.33),
            'b_wl': bp.add_doubles(WL), 'b_flux': bp.add_doubles([1.0] * len(WL)),
            'fits': [{
                'id': 'x-fit', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 300.0,
                'vsini': 45.0, 'vsiniErr': 5.0,
                'he': -1.5, 'heErr': 0.1,
                'metal': -0.3, 'metalErr': 0.1,
                'macro': 12.0, 'macroErr': 2.0,
                # Held fixed in the fit: no error, no measurement.
                'micro': 0.0, 'microErr': 0.0,
                'b_modelWl': bp.add_doubles(WL), 'b_modelFlux': bp.add_doubles([0.99] * len(WL)),
            }],
        }],
        'rv': {
            'id': 'x-rv',
            'points': [
                {'id': 'r1', 'rv': -10.0, 'errFormal': 1.0, 'time': _time(2461000.0)},
                {'id': 'r2', 'rv': 30.0, 'errFormal': 2.0, 'time': _time(2461001.0)},
                {'id': 'r3', 'rv': 5.0, 'errFormal': 1.0, 'time': _time(2461002.0)},
            ],
        },
        'photometry': {
            'id': 'x-phot',
            'lightcurves': {'TESS': {
                'n': 3, 'filters': ['T'],
                'b_bjd': bp.add_doubles([2459000.0, 2459000.1, 2459000.2]),
                'b_flux': bp.add_doubles([1.0, 0.9, 1.0]),
            }},
            'lcFits': {'TESS': [{
                'id': 'x-lcfit', 'isBestFit': True, 'period': 1.5,
                'r1': 0.2, 'r1Err': 0.01, 'r2': 0.1, 'r2Err': 0.02,
                'vscale': 150.0, 'vscaleErr': 10.0,
                't1': 30000.0, 't1Err': 1000.0,
            }]},
            'sedModels': [{
                'id': 'x-sed', 'isBestFit': True, 'ruwe': 1.2,
                'ebvSF': 0.05, 'ebvSFErr': 0.01, 'ebvSFD': 0.07, 'ebvSFDErr': 0.0,
                'logTheta': -9.5, 'logThetaErr': 0.02,
                # ASTRA status: 0 fitted, 1 prescribed, 2 fixed.
                'components': [{
                    'idx': 1, 'teff': 30000.0, 'teff_eu': 500.0, 'teff_ed': 400.0, 'teff_st': 0,
                    'logg': 5.5, 'logg_st': 1, 'z': -0.5, 'z_st': 2,
                }],
            }],
        },
    }
    return write_astra_package([star], blob_pool=bp)


class AstraExtrasTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Extras', description='')
        _, self.result = import_astra_package(self.project, _package())
        self.star = Star.objects.get(project=self.project, name='Extras Star')

    def _params(self, category) -> dict[str, Parameter]:
        return {
            p.cname: p for p in Parameter.objects.filter(analysis__star=self.star, analysis__category=category)
        }

    def test_spectral_fit_rotation_and_helium(self):
        params = self._params(AnalysisCategory.SPECTRAL_FIT)
        self.assertEqual((params['vrot'].value, params['vrot'].error_u), (45.0, 5.0))
        self.assertEqual(params['he'].value, -1.5)
        self.assertFalse(params['he'].fixed)
        # A parameter held fixed in the fit (zero error) is kept, marked fixed ...
        self.assertTrue(params['vmicro'].fixed)
        self.assertEqual((params['vmicro'].value, params['vmicro'].error_u), (0.0, 0.0))
        # ... and goes back to ASTRA unchanged.
        fit = read_astra_package(export_astra_package(self.project, [self.star.pk])).stars[0]['spectra'][0]['fits'][0]
        self.assertEqual((fit['micro'], fit['microErr'], fit['vsini']), (0.0, 0.0, 45.0))

    def test_macroturbulence(self):
        params = self._params(AnalysisCategory.SPECTRAL_FIT)
        self.assertEqual((params['vmacro'].value, params['vmacro'].error_u, params['vmacro'].unit), (12.0, 2.0, 'km/s'))

    def test_metal_is_m_over_h_not_fe_over_h(self):
        params = self._params(AnalysisCategory.SPECTRAL_FIT)
        self.assertEqual((params['mh'].value, params['mh'].unit), (-0.3, 'dex'))
        self.assertNotIn('z', params)
        fit = read_astra_package(export_astra_package(self.project, [self.star.pk])).stars[0]['spectra'][0]['fits'][0]
        self.assertEqual((fit['metal'], fit['metalErr']), (-0.3, 0.1))

    def test_fixed_parameters_stay_out_of_consensus(self):
        consensus = {p.cname: p for p in consensus_queryset(star=self.star)}
        self.assertNotIn('vmicro', consensus)
        self.assertEqual(consensus['he'].value, -1.5)
        # The star's He is ASTRA's adopted fit value; with the fit in the package
        # it is not imported a second time.
        self.assertFalse(
            Parameter.objects.filter(star=self.star, name='he', analysis__isnull=True, average=False).exists(),
        )

    def test_fixed_flag_survives_hdf5_container_merge(self):
        import tempfile

        from analysis.auxil.fileio import read2dict
        from analysis.auxil.multi_fit_hdf5 import get_fit_parameters_dict, write_multi_fit_v2
        from analysis.auxil.read_analyses import get_parameters_generic
        from analysis.services.fit_contribution import _parameters_tuple_dict

        path = tempfile.mktemp(suffix='.h5')
        write_multi_fit_v2(path, category='spectral_fit', fits=[{
            'id': 'f', 'is_best_fit': True,
            'parameters': {'teff': (20000.0, 100.0, 100.0, 'K'), 'micro': (0.0, 0.0, 0.0, 'km/s', True)},
        }])
        data = read2dict(path)
        stored = get_parameters_generic(data)
        self.assertEqual(stored['vmicro'], [0.0, 0.0, 0.0, 'km/s', True])
        self.assertEqual(len(stored['teff']), 4)
        merged = _parameters_tuple_dict({'PARAMETERS': get_fit_parameters_dict(data, 'f')})
        self.assertTrue(merged['micro'][4])
        self.assertFalse(merged['teff'][4])

    def test_rv_curve_statistics(self):
        params = self._params(AnalysisCategory.RV_CURVE)
        self.assertAlmostEqual(params['delta_rv'].value, 40.0)
        self.assertAlmostEqual(params['delta_rv'].error_u, np.hypot(1.0, 2.0))
        self.assertAlmostEqual(params['rv_mean'].value, 25.0 / 3)
        self.assertLess(params['logp'].value, -10)

    def test_lc_fit_relative_radii_and_vscale(self):
        params = self._params(AnalysisCategory.LIGHTCURVE_FIT)
        self.assertEqual((params['rrel_1'].value, params['rrel_2'].value), (0.2, 0.1))
        self.assertEqual(params['vscale'].value, 150.0)
        # LC temperatures are model temperatures, not Teff and not an epoch t0.
        self.assertFalse({'teff_1', 't0_1', 't_1'} & set(params))
        lc_fit = read_astra_package(
            export_astra_package(self.project, [self.star.pk]),
        ).stars[0]['photometry']['lcFits']['TESS'][0]
        self.assertEqual((lc_fit['r1'], lc_fit['r2'], lc_fit['vscale'], lc_fit['t1']), (0.2, 0.1, 150.0, 30000.0))

    def test_sed_extras(self):
        params = self._params(AnalysisCategory.SED_FIT)
        self.assertAlmostEqual(params['ebv_sfd'].value, 0.07)
        self.assertAlmostEqual(params['logtheta'].value, -9.5)

    def test_sed_metallicity_and_not_fitted_components(self):
        params = self._params(AnalysisCategory.SED_FIT)
        # ISIS/ASTRA "z" is [M/H].
        self.assertEqual(params['mh_1'].value, -0.5)
        self.assertNotIn('z_1', params)
        self.assertTrue(params['mh_1'].fixed)     # fixed
        self.assertTrue(params['logg_1'].fixed)   # prescribed
        self.assertFalse(params['teff_1'].fixed)  # fitted
        sed = read_astra_package(
            export_astra_package(self.project, [self.star.pk]),
        ).stars[0]['photometry']['sedModels'][0]
        self.assertEqual((sed['components'][0]['z'], sed['components'][0]['z_st']), (-0.5, 2))

    def test_isis_sed_file_metallicity_is_m_over_h(self):
        import tempfile

        import h5py

        from analysis.auxil.fileio import read2dict
        from analysis.auxil.read_analyses import get_parameters_special_sedfit

        path = tempfile.mktemp(suffix='.h5')
        with h5py.File(path, 'w') as hdf:
            ci = hdf.create_group('results/iminimize/CI')
            for key, value in (('z', -0.2), ('z_l', -0.3), ('z_u', -0.1)):
                ci.create_dataset(key, data=value)
        params = get_parameters_special_sedfit(read2dict(path))
        self.assertEqual(len(params['mh1']), 4)   # no fixed list: a fitted value
        self.assertAlmostEqual(params['mh1'][0], -0.2)

    def test_summary_ruwe_from_best_sed_model(self):
        ruwe = Parameter.objects.filter(star=self.star, name='ruwe').first()
        self.assertIsNotNone(ruwe)
        self.assertAlmostEqual(ruwe.value, 1.2)

    def test_spectrum_provenance(self):
        info = spectrum_provenance(Spectrum.objects.get(star=self.star))
        self.assertEqual((info['origin'], info['origin_id'], info['mode_key']), ('LAMOST', 'obsid:123', 'LRS'))
        self.assertEqual(info['file'], '/data/lamost.fits')
        # Only flat archive metadata is shown.
        self.assertEqual(info['meta'], [['snr', 85.5], ['release', 'DR10']])


class RvStatisticsTests(TestCase):
    def test_flagged_and_secondary_points_are_ignored(self):
        stats = rv_measurement_statistics({
            'rv': np.array([0.0, 10.0, 100.0, -100.0]),
            'err_formal': np.array([1.0, 1.0, 1.0, 1.0]),
            'component': np.array([1, 1, 2, 1]),
            'flagged': np.array([False, False, False, True]),
        })
        self.assertEqual(stats['delta_rv'][0], 10.0)
        self.assertEqual(stats['rv_mean'][0], 5.0)

    def test_too_few_points(self):
        self.assertEqual(rv_measurement_statistics({'rv': np.array([1.0])}), {})


class ParameterNameTests(TestCase):
    def test_vsini_and_micro_aliases(self):
        self.assertEqual(resolve_ingest_parameter_name('vsini')[0], 'vrot')
        self.assertEqual(resolve_ingest_parameter_name('micro')[0], 'vmicro')

    def test_metal_alias(self):
        self.assertEqual(resolve_ingest_parameter_name('metal'), ('mh', 0))
        self.assertEqual(resolve_ingest_parameter_name('metal2'), ('mh', 2))
        self.assertEqual(resolve_ingest_parameter_name('met'), ('z', 0))

    def test_lc_temperatures_are_not_t0(self):
        self.assertIsNone(resolve_ingest_parameter_name('t1'))
        self.assertIsNone(resolve_ingest_parameter_name('t2'))


class FixedParameterOverviewTests(AstraExtrasTests):
    def _rows(self) -> dict:
        from stars.auxil import get_params

        return {
            (row['pinfo'].name, comp['component']): row
            for comp in get_params(self.star.pk) for row in comp['params']
        }

    def test_star_overview_marks_fixed_values(self):
        rows = self._rows()
        # Only a fixed value exists: shown, marked instead of '± 0'.
        self.assertEqual(rows[('vmicro', 'System')]['value'], '0.0 (fixed)')
        self.assertTrue(rows[('he', 'System')]['value'].startswith('-1.5'))
        self.assertNotIn(('he', 'Primary'), rows)   # star value not doubled (see SummaryValueTests)

    def test_fixed_value_listed_beside_consensus(self):
        from analysis.services import parameter_io

        fit_he = Parameter.objects.get(star=self.star, name='he', component=0, average=False)
        parameter_io.create_measurement(
            star=self.star, name='he', component=0, value=-2.0, unit='dex', fixed=True,
            parameter_source=Parameter.objects.filter(
                star=self.star, name='ruwe', analysis__isnull=True, average=False,
            ).first().parameter_source,
        )
        he = self._rows()[('he', 'System')]
        self.assertTrue(he['value'].startswith(str(fit_he.value)))
        self.assertEqual([o['value'] for o in he['other_measurements']], ['-2.0 (fixed)'])


class ConsensusCleanupTests(TestCase):
    def test_cache_without_measurements_is_removed(self):
        from analysis.services import parameter_io
        from analysis.services.parameter_consensus import sync_consensus_for_star

        project = Project.objects.create(name='Cleanup', description='')
        star = Star.objects.create(project=project, name='Cleanup Star', ra=1.0, dec=2.0)
        from analysis.models.parameter_source import ParameterSource, ParameterSourceKind

        source = ParameterSource.objects.create(name='Catalog', project=project, kind=ParameterSourceKind.CATALOG)
        param = parameter_io.create_measurement(
            star=star, name='z', value=-0.5, error_l=0.1, error_u=0.1, unit='dex', parameter_source=source,
        )
        self.assertTrue(consensus_queryset(star=star).filter(name='z').exists())
        # E.g. renamed to "mh" by a re-ingest: the old consensus must not linger.
        Parameter.objects.filter(pk=param.pk).delete()
        sync_consensus_for_star(star)
        self.assertFalse(consensus_queryset(star=star).filter(name='z').exists())


class SummaryValueTests(TestCase):
    """ASTRA's star values (adopted from the best fits) without and with the fits in the package."""

    def _import(self, spectra):
        star = {
            'id': 'sum-star', 'alias': 'Summary Star', 'ra': 1.0, 'dec': 2.0, 'spectra': spectra,
            'teff': 20000.0, 'e_teff': 300.0, 'logg': 5.5, 'e_logg': 0.1, 'he': -1.0,
        }
        project = Project.objects.create(name='Summary values', description='')
        import_astra_package(project, write_astra_package([star], blob_pool=BlobPool()))
        return Star.objects.get(project=project)

    def test_star_values_without_fits(self):
        star = self._import([])
        summary = {p.name: p for p in Parameter.objects.filter(star=star, analysis__isnull=True, average=False)}
        self.assertEqual((summary['teff'].value, summary['teff'].component), (20000.0, 1))
        # He without an error was held fixed in ASTRA's fit: kept, marked.
        self.assertTrue(summary['he'].fixed)

    def test_star_values_with_fits_count_once(self):
        bp = BlobPool()
        star = self._import([])
        Parameter.objects.filter(star=star).delete()
        wl = [4000.0 + i for i in range(10)]
        spectra = [{
            'id': 'sum-spec', 'instrument': 'Echelle', 'time': {'bjd': 2461282.33},
            'b_wl': bp.add_doubles(wl), 'b_flux': bp.add_doubles([1.0] * 10),
            'fits': [{'id': 'sum-fit', 'isBestFit': True, 'teff': 20000.0, 'teffErr': 300.0,
                      'logg': 5.5, 'loggErr': 0.1}],
        }]
        star_json = {
            'id': 'sum-star', 'alias': 'Summary Star', 'ra': 1.0, 'dec': 2.0, 'spectra': spectra,
            'teff': 20000.0, 'e_teff': 300.0, 'logg': 5.5, 'e_logg': 0.1, 'he': -1.0,
        }
        import_astra_package(star.project, write_astra_package([star_json], blob_pool=bp))
        teff = Parameter.objects.filter(star=star, name='teff', average=False)
        self.assertEqual(list(teff.values_list('analysis__category', flat=True)), ['spectral_fit'])
        # He is not in the fit: the star value still arrives.
        self.assertTrue(Parameter.objects.filter(star=star, name='he', analysis__isnull=True).exists())
        consensus = {p.name: p for p in consensus_queryset(star=star)}
        self.assertEqual(consensus['teff'].error_u, 300.0)   # not shrunk by a duplicate


class AdoptedValueTests(TestCase):
    """Star values ASTRA adopts from RV, LC and SED fits are not imported next to those fits."""

    def test_rv_and_sed_values_come_from_the_fits(self):
        bp = BlobPool()
        star = {
            'id': 'adopt', 'alias': 'Adopted Star', 'ra': 1.0, 'dec': 2.0, 'spectra': [],
            'rvK': 40.0, 'rvEK': 1.0, 'rvPeriod': 2.5, 'rvEPeriod': 0.01,
            'sedMass1': 0.5, 'sedEMass1': 0.05, 'photIncl': 80.0, 'photEIncl': 2.0,
            'rv': {
                'id': 'adopt-rv',
                'points': [
                    {'id': 'a', 'rv': -30.0, 'errFormal': 1.0, 'time': {'bjd': 2461000.0}},
                    {'id': 'b', 'rv': 30.0, 'errFormal': 1.0, 'time': {'bjd': 2461001.0}},
                ],
                'fits': [{'id': 'adopt-fit', 'isBestFit': True, 'K': 40.0, 'KErr': 1.0, 'gamma': 0.0,
                          'period': 2.5, 'periodErr': 0.01, 'phi': 0.0}],
            },
        }
        project = Project.objects.create(name='Adopted', description='')
        import_astra_package(project, write_astra_package([star], blob_pool=bp))
        star_obj = Star.objects.get(project=project)
        summary = set(
            Parameter.objects.filter(star=star_obj, analysis__isnull=True, average=False)
            .values_list('name', flat=True)
        )
        # No RV fit copies; mass and inclination have no fit in this package, so they stay.
        self.assertFalse({'k', 'p'} & summary)
        self.assertTrue({'m', 'incl'} <= summary)


class IdenticalMeasurementTests(TestCase):
    """One result reported twice (e.g. a joint ASTRA fit stored on each spectrum) counts once."""

    def test_identical_values_do_not_shrink_the_error(self):
        from analysis.models.parameter_source import ParameterSource
        from analysis.services import parameter_io

        project = Project.objects.create(name='Identical', description='')
        star = Star.objects.create(project=project, name='Twice', ra=1.0, dec=2.0)
        for i, value in enumerate((100.0, 100.0)):
            source = ParameterSource.objects.create(project=project, name=f'cat {i}')
            parameter_io.create_measurement(
                star=star, name='vrot', value=value, error_l=10.0, error_u=10.0, unit='km/s',
                parameter_source=source,
            )
        consensus = consensus_queryset(star=star).get(name='vrot')
        self.assertEqual((consensus.value, consensus.error_u), (100.0, 10.0))
        # A different value is a second measurement and is averaged in.
        other = ParameterSource.objects.create(project=project, name='cat 3')
        parameter_io.create_measurement(
            star=star, name='vrot', value=120.0, error_l=10.0, error_u=10.0, unit='km/s', parameter_source=other,
        )
        consensus = consensus_queryset(star=star).get(name='vrot')
        self.assertAlmostEqual(consensus.value, 110.0)
        self.assertAlmostEqual(consensus.error_u, 10.0 / 2 ** 0.5)
