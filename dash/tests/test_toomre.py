"""Toomre diagram: contours from Anguiano et al. (2020) and the project's stars."""
import math

from bokeh.models import GlyphRenderer, TapTool
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from analysis.models.parameter_source import ParameterSource
from analysis.services import parameter_io
from dash.kinematic_contours import FRAME_SHIFT, MEAN, toomre_contour
from dash.toomre import plot_toomre, toomre_points
from stars.models import Project, Star


class ContourTests(SimpleTestCase):
    def test_contours_surround_the_population_means(self):
        for pop in ('thin', 'thick', 'halo'):
            xs, ys = toomre_contour(pop)
            self.assertEqual((xs[0], ys[0]), (xs[-1], ys[-1]))   # closed
            self.assertLess(min(xs), MEAN[pop][1])
            self.assertGreater(max(xs), MEAN[pop][1])
        # Thin disk: V about 179 to 280 km/s, up to about 79 km/s in sqrt(U^2+W^2)
        # (the values ASTRA's contour files have).
        xs, ys = toomre_contour('thin')
        self.assertAlmostEqual(min(xs), 179.4, delta=1.0)
        self.assertAlmostEqual(max(ys), 79.0, delta=1.0)


class ToomrePlotTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Toomre', slug='toomre', description='')
        self.source = ParameterSource.objects.create(project=self.project, name='Literature')

    def _star(self, name, u, v, w, **extra):
        star = Star.objects.create(project=self.project, name=name, ra=1.0, dec=2.0)
        for pname, value in (('gal_u', u), ('gal_v', v), ('gal_w', w), *extra.items()):
            parameter_io.create_measurement(
                star=star, name=pname, value=value, error_l=2.0, error_u=2.0,
                unit='km/s' if pname.startswith('gal_') else '', parameter_source=self.source,
            )
        return star

    def test_points_are_galactocentric(self):
        self._star('gam02 And', -2.0, -14.2, -14.1, p_thin=0.97)
        Star.objects.create(project=self.project, name='No kinematics', ra=3.0, dec=4.0)
        (point,) = toomre_points(self.project)
        self.assertAlmostEqual(point['v'], -14.2 + FRAME_SHIFT[1])
        self.assertAlmostEqual(point['s'], math.hypot(-2.0 + FRAME_SHIFT[0], -14.1 + FRAME_SHIFT[2]))
        self.assertEqual(point['populations'], 'thin 97 %')

    def test_plot(self):
        self._star('A', -2.0, -14.2, -14.1)
        fig = plot_toomre(self.project, theme='dark')
        self.assertEqual(
            [item.label['value'] for item in fig.legend[0].items],
            ['Thin disk (2σ)', 'Thick disk (2σ)', 'Halo (2σ)', 'Stars'],
        )
        stars = next(r for r in fig.renderers if isinstance(r, GlyphRenderer) and 'url' in r.data_source.data)
        self.assertEqual(stars.data_source.data['url'], [f'/w/toomre/systems/stars/{Star.objects.get(name="A").pk}'])
        self.assertTrue(any(isinstance(t, TapTool) for t in fig.tools))

    def test_endpoint(self):
        client = APIClient()
        response = client.get('/api/dash/toomre/toomre/?theme=light')
        if response.status_code in (401, 403, 404):
            from django.contrib.auth import get_user_model

            client.force_authenticate(get_user_model().objects.create_superuser('admin', 'a@example.org', 'x'))
            response = client.get('/api/dash/toomre/toomre/?theme=light')
        self.assertEqual((response.status_code, response.data['status']), (200, 'empty'))
        self._star('A', -2.0, -14.2, -14.1)
        response = client.get('/api/dash/toomre/toomre/?theme=light')
        self.assertEqual(response.data['status'], 'ready')
        self.assertIn('item', response.data['plot'])
