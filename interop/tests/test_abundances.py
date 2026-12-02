"""Element abundances from ASTRA spectral fits and star values."""
from bokeh.models import GlyphRenderer
from django.test import TestCase

from analysis.categories import AnalysisCategory
from analysis.models import Analysis, Parameter
from analysis.services.parameter_consensus import consensus_queryset
from interop.astra_package import write_astra_package
from interop.blob_pool import BlobPool
from interop.import_service import import_astra_package
from stars.api.star_detail import build_star_detail_payload
from stars.auxil import get_params
from stars.models import Project, Star
from stars.services.abundances import plot_abundance_pattern

WL = [4000.0 + i for i in range(10)]


def _fit(bp, fit_id, *, best=False, abund=None, n_comp=1):
    return {
        'id': fit_id, 'isBestFit': best, 'nComp': n_comp, 'teff': 30000.0, 'teffErr': 300.0,
        'b_modelWl': bp.add_doubles(WL), 'b_modelFlux': bp.add_doubles([0.99] * 10),
        'abund': abund or {},
    }


def _package():
    bp = BlobPool()
    two_comp = {
        'c1': {
            'FE': {'v': -4.04, 'e': 0.1, 'b': 0, 'f': False},     # [Fe/H] = +0.50
            'SI': {'v': -6.0, 'e': 0.0, 'b': -1, 'f': False},     # upper limit, [Si/H] < -0.46
            'C': {'v': -4.84, 'e': 0.0, 'b': 0, 'f': True},       # held at solar
            'XX': {'v': -5.0, 'e': 0.1, 'b': 0, 'f': False},      # unknown element
            'NI': {'v': 10.0, 'e': 0.0, 'b': 0, 'f': True},       # switched off
        },
        'c2': {'FE': {'v': -4.74, 'e': 0.2, 'b': 0, 'f': False}},
    }
    star = {
        'id': 'ab-star', 'alias': 'Abundance Star', 'ra': 30.0, 'dec': 42.0,
        'abund_fe': -4.04, 'e_abund_fe': 0.1, 'abund_fe_limit': 0,
        'abund_si': -6.0, 'e_abund_si': 0.0, 'abund_si_limit': -1,
        'spectra': [{
            'id': 'ab-spec', 'instrument': 'Echelle', 'time': {'bjd': 2461282.33},
            'b_wl': bp.add_doubles(WL), 'b_flux': bp.add_doubles([1.0] * 10),
            'fits': [
                _fit(bp, 'ab-best', best=True, abund=two_comp, n_comp=2),
                # Appended to the container: its limit flag must survive the merge.
                _fit(bp, 'ab-other', abund={'c1': {'MG': {'v': -6.0, 'e': 0, 'b': 1, 'f': False}}}),
            ],
        }],
    }
    return write_astra_package([star], blob_pool=bp)


class AbundanceTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Abundances', description='')
        import_astra_package(self.project, _package())
        self.star = Star.objects.get(project=self.project, name='Abundance Star')
        self.fit = Analysis.objects.get(star=self.star, category=AnalysisCategory.SPECTRAL_FIT)

    def _fit_param(self, name, component):
        return Parameter.objects.get(analysis=self.fit, name=name, component=component)

    def test_fit_abundances_become_parameters(self):
        fe = self._fit_param('ab_fe', 1)
        self.assertEqual((fe.value, fe.error_u, fe.limit, fe.fixed), (-4.04, 0.1, 0, False))
        self.assertEqual(self._fit_param('ab_si', 1).limit, -1)
        self.assertTrue(self._fit_param('ab_c', 1).fixed)
        self.assertEqual(self._fit_param('ab_fe', 2).value, -4.74)
        names = set(Parameter.objects.filter(analysis=self.fit).values_list('name', flat=True))
        self.assertNotIn('ab_ni', names)   # switched off

    def test_limit_flag_survives_container_merge(self):
        from analysis.services.fit_contribution import fit_parameters_for_api

        rows = {r['name']: r for r in fit_parameters_for_api(self.fit, 'ab-other')}
        self.assertEqual((rows['ab_mg']['limit'], rows['ab_mg']['error_display']), (1, 'lower limit'))

    def test_limits_and_fixed_values_stay_out_of_consensus(self):
        consensus = {(p.name, p.component) for p in consensus_queryset(star=self.star)}
        self.assertIn(('ab_fe', 1), consensus)
        self.assertNotIn(('ab_si', 1), consensus)
        self.assertNotIn(('ab_c', 1), consensus)

    def test_star_page_table(self):
        ab = build_star_detail_payload(self.star)['abundances']
        self.assertEqual([c['label'] for c in ab['components']], ['Primary', 'Secondary'])
        rows = {r['element']: r['cells'] for r in ab['rows']}
        self.assertEqual(list(rows), ['C', 'Si', 'Fe'])          # by atomic number
        self.assertEqual(rows['Fe']['1']['display'], '0.5 ± 0.1')
        self.assertAlmostEqual(rows['Fe']['2']['x_h'], -0.20)
        self.assertEqual(rows['Si']['1']['display'], '< -0.46')
        self.assertEqual(rows['C']['1']['display'], '0.0 (fixed)')
        # Abundances are not in the general parameter table.
        names = {row['pinfo'].name for comp in get_params(self.star.pk) for row in comp['params']}
        self.assertFalse({n for n in names if n.startswith('ab_')})

    def test_pattern_plot(self):
        ab = build_star_detail_payload(self.star)['abundances']
        fig = plot_abundance_pattern(ab, theme='light')
        markers = {
            (r.glyph.marker, r.glyph.fill_alpha) for r in fig.renderers
            if isinstance(r, GlyphRenderer) and type(r.glyph).__name__ == 'Scatter'
        }
        self.assertIn(('inverted_triangle', 0.85), markers)   # Si upper limit
        self.assertIn(('circle', 0.0), markers)               # C fixed (hollow)
        self.assertEqual([i.label['value'] for i in fig.legend[0].items], ['Primary', 'Secondary'])
        self.assertEqual(fig.xaxis[0].major_label_overrides, {0: 'C', 1: 'Si', 2: 'Fe'})

    def test_plot_endpoint(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(get_user_model().objects.create_superuser('admin', 'a@example.org', 'x'))
        response = client.get(f'/api/systems/stars/{self.star.pk}/abundances/?theme=dark')
        self.assertEqual(response.status_code, 200)
        self.assertIn('item', response.data)
        bare = Star.objects.create(project=self.project, name='Bare', ra=1.0, dec=2.0)
        self.assertEqual(client.get(f'/api/systems/stars/{bare.pk}/abundances/').status_code, 404)


class StarAbundanceTests(TestCase):
    def test_star_values_without_fit_abundances(self):
        star = {
            'id': 'ab-only', 'alias': 'Star Values', 'ra': 1.0, 'dec': 2.0, 'spectra': [],
            'abund_fe': -4.04, 'e_abund_fe': 0.1, 'abund_si': -6.0, 'abund_si_limit': -1,
            'abund_ni': 10.0,
        }
        project = Project.objects.create(name='Star abundances', description='')
        import_astra_package(project, write_astra_package([star], blob_pool=BlobPool()))
        params = {p.name: p for p in Parameter.objects.filter(star__project=project, average=False)
                  if p.name.startswith('ab_')}
        self.assertEqual(set(params), {'ab_fe', 'ab_si'})
        self.assertEqual((params['ab_fe'].component, params['ab_si'].limit), (1, -1))
