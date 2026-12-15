############################################################################
####  Gaia data for "The EDR3 Hot Subdwarf Catalogue" project.            ####
####  Thin wrapper around stars.services.gaia_import (Gaia DR4 from the   ####
####  ESA archive; a star's Gaia DR3 id is mapped to DR4).               ####
############################################################################

import os
import sys

sys.path.append('../')
os.environ["DJANGO_SETTINGS_MODULE"] = "AOTS.settings"

import django  # noqa: E402

django.setup()

from stars.models import Project  # noqa: E402
from stars.services.gaia_import import import_gaia_for_star  # noqa: E402

PROJECT_NAME = 'The EDR3 Hot Subdwarf Catalogue'

if __name__ == '__main__':
    for project in Project.objects.filter(name=PROJECT_NAME):
        print(project)
        for star in project.star_set.all():
            result = import_gaia_for_star(star)
            print(f'\t{star.name}: {result.status} - {result.message}')
