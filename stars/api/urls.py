from django.urls import include, path
from rest_framework import routers

from .gaia_views import star_fetch_gaia_dr3, stars_fetch_gaia_dr3_bulk
from .photometry_views import stars_fetch_photometry_vizier_bulk
from .plots import star_abundance_plot, star_analysis_plots, star_sed_plot
from .reference_views import (
    star_reference_delete,
    star_references_add,
    star_references_fetch_simbad,
)
from .simbad_views import star_sync_simbad_identifiers, stars_sync_simbad_identifiers_bulk
from .star_detail import star_detail_bootstrap, star_parameters_overview
from .star_mutations import (
    bulk_upload_stars,
    create_star_from_form,
    resolve_simbad,
    star_editable_parameters,
    star_fetch_photometry_vizier,
    star_photometry_options,
    star_update_parameters,
    star_update_photometry,
)
from .tess_views import star_fetch_tess_lightcurves, stars_fetch_tess_bulk
from .views import (
    IdentifierViewSet,
    StarViewSet,  # star_remove_tag, star_add_tag,
    TagViewSet,
    getStarSpecfiles,
)

###from django.urls import include, re_path

app_name = 'stars-api'

router = routers.DefaultRouter()
router.register(r'stars', StarViewSet)
router.register(r'tags', TagViewSet)
router.register(r'identifiers', IdentifierViewSet, basename='identifier')

urlpatterns = [
    # Static star paths must come before the router (otherwise e.g. resolve-simbad
    # is captured as stars/<pk>/).
    path('stars/resolve-simbad/', resolve_simbad, name='star-resolve-simbad'),
    path('stars/create-from-form/', create_star_from_form, name='star-create-from-form'),
    path('stars/bulk-upload/', bulk_upload_stars, name='star-bulk-upload'),
    path('stars/gaia/fetch-bulk/', stars_fetch_gaia_dr3_bulk, name='stars-fetch-gaia-bulk'),
    path('stars/tess/fetch-bulk/', stars_fetch_tess_bulk, name='stars-fetch-tess-bulk'),
    path(
        'stars/simbad/fetch-bulk/',
        stars_sync_simbad_identifiers_bulk,
        name='stars-sync-simbad-identifiers-bulk',
    ),
    path(
        'stars/photometry/fetch-vizier-bulk/',
        stars_fetch_photometry_vizier_bulk,
        name='stars-fetch-photometry-vizier-bulk',
    ),
    path(
        'stars/<int:star_pk>/specfiles/',
        getStarSpecfiles,
        name='stars_specfiles',
    ),
    path('stars/<int:pk>/sed/', star_sed_plot, name='star-sed-plot'),
    path('stars/<int:pk>/abundances/', star_abundance_plot, name='star-abundance-plot'),
    path('stars/<int:pk>/analysis-plots/', star_analysis_plots, name='star-analysis-plots'),
    path('stars/<int:pk>/detail/', star_detail_bootstrap, name='star-detail-bootstrap'),
    path(
        'stars/<int:pk>/parameters/',
        star_parameters_overview,
        name='star-parameters-overview',
    ),
    path(
        'stars/<int:pk>/photometry/options/',
        star_photometry_options,
        name='star-photometry-options',
    ),
    path(
        'stars/<int:pk>/photometry/',
        star_update_photometry,
        name='star-update-photometry',
    ),
    path(
        'stars/<int:pk>/gaia/fetch/',
        star_fetch_gaia_dr3,
        name='star-fetch-gaia-dr3',
    ),
    path(
        'stars/<int:pk>/tess/fetch/',
        star_fetch_tess_lightcurves,
        name='star-fetch-tess-lightcurves',
    ),
    path(
        'stars/<int:pk>/photometry/from-vizier/',
        star_fetch_photometry_vizier,
        name='star-fetch-photometry-vizier',
    ),
    path('stars/<int:pk>/references/', star_references_add, name='star-references-add'),
    path('stars/<int:pk>/references/simbad/', star_references_fetch_simbad, name='star-references-simbad'),
    path('stars/<int:pk>/references/<int:ref_pk>/', star_reference_delete, name='star-reference-delete'),
    path(
        'stars/<int:pk>/simbad/identifiers/',
        star_sync_simbad_identifiers,
        name='star-sync-simbad-identifiers',
    ),
    path(
        'stars/<int:pk>/parameters/editable/',
        star_editable_parameters,
        name='star-editable-parameters',
    ),
    path(
        'stars/<int:pk>/parameters/edit/',
        star_update_parameters,
        name='star-update-parameters',
    ),
    path('', include(router.urls)),
]
