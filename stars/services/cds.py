"""
CDS services (VizieR, SIMBAD) with mirror fallback.

CDS (Strasbourg) was down for days in December 2026; ASTRA switched to the
mirrors then (VizieR at CfA and IDIA, SIMBAD at Harvard). Each call tries the
server that answered last first, then the others in order, so one dead host
costs one timeout and not one per query. Empty results are answers; only
errors move on to the next mirror.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

logger = logging.getLogger(__name__)

VIZIER_SERVERS = ('vizier.cds.unistra.fr', 'vizier.cfa.harvard.edu', 'vizier.idia.ac.za')
SIMBAD_SERVERS = ('simbad.cds.unistra.fr', 'simbad.harvard.edu')
TIMEOUT_S = 20

_preferred: dict[str, str] = {}


class CdsUnavailable(Exception):
    """No mirror of the service answered."""


def _ordered(service: str, servers: tuple[str, ...]) -> list[str]:
    first = _preferred.get(service)
    return [first, *(s for s in servers if s != first)] if first in servers else list(servers)


def _with_mirrors[T](service: str, servers: tuple[str, ...], call: Callable[[str], T]) -> T:
    errors = []
    for server in _ordered(service, servers):
        try:
            result = call(server)
        except Exception as exc:   # connection, HTTP and TAP errors alike
            logger.info('%s mirror %s failed: %s', service, server, exc)
            errors.append(f'{server}: {type(exc).__name__}')
            continue
        _preferred[service] = server
        return result
    raise CdsUnavailable(f'{service} is not reachable (' + '; '.join(errors) + ').')


def vizier_query_region(catalog: str, columns: list[str], coordinates, radius):
    """VizieR cone query (astroquery TableList) on the first VizieR mirror that answers."""
    from astroquery.vizier import Vizier

    def call(server):
        return Vizier(catalog=catalog, columns=columns, vizier_server=server, timeout=TIMEOUT_S).query_region(
            coordinates, radius=radius,
        )

    return _with_mirrors('VizieR', VIZIER_SERVERS, call)


SIMBAD_TIMEOUT_S = 45
_SIMBAD_NUMERIC = ('ra', 'dec')


def simbad_query(adql: str, *, session=None) -> list[dict]:
    """
    ADQL on SIMBAD's TAP service, first mirror that answers. Rows are dicts
    (lower-case column names; ra/dec as floats). Sent directly: astroquery's
    Simbad client first reads a capabilities endpoint the mirror does not serve.
    """
    import csv
    import io

    import requests

    http = session or requests

    def call(server):
        response = http.post(
            f'https://{server}/simbad/sim-tap/sync',
            data={'REQUEST': 'doQuery', 'LANG': 'ADQL', 'FORMAT': 'csv', 'QUERY': adql},
            timeout=SIMBAD_TIMEOUT_S,
        )
        if response.status_code != 200:
            raise ConnectionError(f'HTTP {response.status_code}')
        rows = []
        for row in csv.DictReader(io.StringIO(response.text)):
            row = {(key or '').strip().lower(): value for key, value in row.items()}
            for key in _SIMBAD_NUMERIC:
                if row.get(key) not in (None, ''):
                    try:
                        row[key] = float(row[key])
                    except ValueError:
                        pass
            rows.append(row)
        return rows

    return _with_mirrors('SIMBAD', SIMBAD_SERVERS, call)


def adql_string(value: str) -> str:
    """A value for an ADQL string literal (single quotes doubled)."""
    return (value or '').strip().replace("'", "''")


# Sesame name resolver (SIMBAD data: main id, position, spectral type, aliases),
# at CDS and on the VizieR mirrors. Answers in well under a second when SIMBAD's
# own TAP mirror is overloaded, so name lookups try it first.
SESAME_URLS = (
    'https://cds.unistra.fr/cgi-bin/nph-sesame/-oxpI/S',
    'https://vizier.cfa.harvard.edu/viz-bin/nph-sesame/-oxpI/S',
    'https://vizier.idia.ac.za/viz-bin/nph-sesame/-oxpI/S',
)
SESAME_TIMEOUT_S = 15
SESAME_MAX_BYTES = 512 * 1024


def _parse_sesame(xml_text: str) -> dict | None:
    """The SIMBAD resolver block of a Sesame -oxpI answer; None when nothing was found."""
    import xml.etree.ElementTree as ET  # expat >= 2.4.1 refuses entity amplification

    root = ET.fromstring(xml_text)
    resolver = root.find('.//Resolver')
    if resolver is None:
        return None

    def text(tag):
        node = resolver.find(tag)
        return (node.text or '').strip() if node is not None and node.text else ''

    try:
        ra, dec = float(text('jradeg')), float(text('jdedeg'))
    except ValueError:
        return None
    return {
        'main_id': text('oname'),
        'ra': ra,
        'dec': dec,
        'sp_type': text('spType'),
        'aliases': [(node.text or '').strip() for node in resolver.findall('alias') if (node.text or '').strip()],
    }


def sesame(name: str, *, session=None) -> dict | None:
    """Resolve ``name`` through SIMBAD via Sesame: {main_id, ra, dec, sp_type, aliases} or None."""
    from urllib.parse import quote

    import requests

    http = session or requests
    name = (name or '').strip()
    if not name:
        return None

    def call(url):
        response = http.get(f'{url}?{quote(name)}', timeout=SESAME_TIMEOUT_S)
        if response.status_code != 200:
            raise ConnectionError(f'HTTP {response.status_code}')
        if len(response.content) > SESAME_MAX_BYTES:
            raise ValueError('Sesame answer too large')
        return _parse_sesame(response.text)

    return _with_mirrors('Sesame', SESAME_URLS, call)
