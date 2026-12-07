"""Literature references of a star: SIMBAD bibliography, add and remove by bibcode."""

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from AOTS.permissions_helpers import get_object_if_allowed
from stars.models import Star, StarReference
from stars.services.references import fetch_simbad_references, reference_payload

# ADS bibcodes are 19 characters; allow some slack for other identifiers (arXiv, DOI-like).
MAX_BIBCODE_LENGTH = 32


def _references(star):
    return [reference_payload(ref) for ref in star.references.all()]


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def star_references_fetch_simbad(request, pk):
    star = get_object_if_allowed(Star, request, pk, select_related=('project',), require_edit=True)
    result = fetch_simbad_references(star)
    code = status.HTTP_502_BAD_GATEWAY if result['status'] == 'error' else status.HTTP_200_OK
    return Response(dict(result, references=_references(star)), status=code)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def star_references_add(request, pk):
    star = get_object_if_allowed(Star, request, pk, select_related=('project',), require_edit=True)
    bibcode = str(request.data.get('bibcode') or '').strip()
    if not bibcode or len(bibcode) > MAX_BIBCODE_LENGTH or any(c.isspace() for c in bibcode):
        return Response(
            {'detail': 'Give an ADS bibcode, e.g. 2024A&A...686A.164W.'}, status=status.HTTP_400_BAD_REQUEST,
        )
    StarReference.objects.get_or_create(star=star, bibcode=bibcode, defaults={'source': 'manual'})
    return Response({'references': _references(star)})


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def star_reference_delete(request, pk, ref_pk):
    star = get_object_if_allowed(Star, request, pk, select_related=('project',), require_edit=True)
    get_object_or_404(StarReference, pk=ref_pk, star=star).delete()
    return Response({'references': _references(star)})
