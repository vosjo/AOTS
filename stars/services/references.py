"""Readable form of ADS bibcodes (YYYYJJJJJVVVVMPPPPA)."""

from __future__ import annotations

# SIMBAD TAP with mirror fallback (stars.services.cds).
from stars.services.cds import SIMBAD_SERVERS as SIMBAD_TAP_MIRRORS  # noqa: F401
from stars.services.cds import CdsUnavailable as SimbadUnavailable


def describe_bibcode(bibcode: str) -> dict:
    """
    Year, journal, volume and page of a 19-character ADS bibcode, e.g.
    "2024A&A...686A.164W" -> A&A 686, A164 (2024). Other strings come back as
    they are (``text`` = bibcode).
    """
    code = (bibcode or '').strip()
    if len(code) != 19 or not code[:4].isdigit():
        return {'year': '', 'journal': '', 'volume': '', 'page': '', 'text': code}
    year = code[:4]
    if code[4:9] == 'arXiv' and code[9:18].isdigit():
        number = f'{code[9:13]}.{code[13:18]}'   # new-style arXiv id
        return {'year': year, 'journal': 'arXiv', 'volume': number, 'page': '', 'text': f'arXiv:{number} ({year})'}
    journal = code[4:9].strip('.')
    volume = code[9:13].strip('.')
    qualifier = code[13].strip('.')
    page = code[14:18].strip('.')
    page = f'{qualifier}{page}' if qualifier and qualifier.isalpha() else page
    parts = [journal]
    if volume:
        parts.append(f' {volume}')
    if page:
        parts.append(f', {page}')
    return {
        'year': year, 'journal': journal, 'volume': volume, 'page': page,
        'text': f'{"".join(parts)} ({year})',
    }


def simbad_tap(adql: str, *, session=None) -> list[dict]:
    """Run an ADQL query on SIMBAD (first mirror that answers); rows as dicts."""
    from stars.services import cds

    return cds.simbad_query(adql, session=session)


def simbad_bibcodes(name: str, *, query=None) -> list[str]:
    """SIMBAD's bibliography of the object known by ``name`` (empty if unknown)."""
    query = query or simbad_tap
    ident = (name or '').strip().replace("'", "''")
    if not ident:
        return []
    rows = query(
        'SELECT ref.bibcode FROM ref JOIN has_ref ON ref.oidbib = has_ref.oidbibref '
        f"JOIN ident ON has_ref.oidref = ident.oidref WHERE ident.id = '{ident}'",
    )
    return [str(row.get('bibcode') or '').strip() for row in rows if str(row.get('bibcode') or '').strip()]


def fetch_simbad_references(star, *, query=None) -> dict:
    """
    Add SIMBAD's bibliography of a star as references (source "SIMBAD"). The
    star's name is tried first, then its aliases (e.g. "Gaia DR3 …").
    Returns {status, detail, added, total}.
    """
    from stars.models import StarReference

    names = [star.name, *star.identifier_set.values_list('name', flat=True)]
    try:
        bibcodes = []
        for name in dict.fromkeys(n for n in names if n):
            bibcodes = simbad_bibcodes(name, query=query)
            if bibcodes:
                break
    except SimbadUnavailable as exc:
        return {'status': 'error', 'detail': str(exc), 'added': 0, 'total': 0}
    if not bibcodes:
        return {'status': 'not_found', 'detail': f'SIMBAD knows no references for {star.name!r}.', 'added': 0, 'total': 0}
    added = 0
    for bibcode in dict.fromkeys(bibcodes):
        _ref, created = StarReference.objects.get_or_create(star=star, bibcode=bibcode, defaults={'source': 'SIMBAD'})
        added += created
    return {
        'status': 'ok',
        'detail': f'Added {added} reference(s) from SIMBAD ({len(set(bibcodes)) - added} already present).',
        'added': added,
        'total': len(set(bibcodes)),
    }


def reference_payload(ref) -> dict:
    """A reference as the star page shows it."""
    return dict(describe_bibcode(ref.bibcode), pk=ref.pk, bibcode=ref.bibcode, url=ref.ads_url, source=ref.source)
