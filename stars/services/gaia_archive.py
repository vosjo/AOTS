"""
Gaia DR4 from the ESA Gaia archive (TAP, ADQL), the Gaia release AOTS uses.

As in ASTRA (catalog/GaiaRelease): VizieR had no DR4 table on release day
(2026-12-02), so queries go to ``gaiadr4.gaia_source`` on the ESA archive.
DR4 positions refer to epoch J2017.5 (DR3: J2016.0). About 1.6 % of DR3
sources carry a new id in DR4; ``gaiadr4.dr3_neighbourhood`` links the two,
and SIMBAD and most published tables still name stars by their DR3 id.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

RELEASE = 'DR4'
LABEL = 'Gaia DR4'
PREVIOUS_RELEASE = 'DR3'
TAP_URL = 'https://gea.esac.esa.int/tap-server/tap/sync'
SOURCE_TABLE = 'gaiadr4.gaia_source'
NEIGHBOURHOOD_TABLE = 'gaiadr4.dr3_neighbourhood'
REFERENCE_EPOCH = 2017.5   # Julian year of ra/dec

# ESA's anonymous queue is often full after a release ("maximum number of
# jobs allowed per user in the queue (50)"); the same query usually goes
# through some fifteen seconds later (ASTRA's experience on release day).
THROTTLED_WAIT_S = 15
THROTTLED_WAIT_MAX_S = 120
MAX_ATTEMPTS = 3
TIMEOUT_S = 60
IDS_PER_QUERY = 500

_ID_RE = re.compile(r'(\d{6,})')


class GaiaArchiveError(Exception):
    """The archive could not answer (network, HTTP error, unexpected reply)."""


class GaiaArchiveBusy(GaiaArchiveError):
    """The archive kept answering HTTP 429 (queue full); try again later."""


def _mag_error(band: str, zero_point_error: float) -> str:
    # Magnitude error from the flux error plus the zero-point uncertainty,
    # as VizieR derives e_Gmag etc. (and ASTRA's archive column map).
    return (
        f'SQRT(POWER(1.0857362*phot_{band}_mean_flux_error/phot_{band}_mean_flux,2)'
        f'+POWER({zero_point_error},2))'
    )


# gaia_source columns of a record, with VizieR-like magnitude errors.
_SELECT = ', '.join((
    'source_id', 'ra', 'dec',
    'parallax', 'parallax_error', 'pmra', 'pmra_error', 'pmdec', 'pmdec_error',
    'ruwe', 'pmra_pmdec_corr', 'parallax_pmra_corr', 'parallax_pmdec_corr',
    'phot_g_mean_mag', f'{_mag_error("g", 0.0027553202)} AS phot_g_mean_mag_error',
    'phot_bp_mean_mag', f'{_mag_error("bp", 0.0027901700)} AS phot_bp_mean_mag_error',
    'phot_rp_mean_mag', f'{_mag_error("rp", 0.0037793818)} AS phot_rp_mean_mag_error',
))


@dataclass
class GaiaRecord:
    """One gaia_source row (DR4), in mas, mas/yr and mag."""

    source_id: str
    dr3_source_id: str = ''
    ra: float | None = None
    dec: float | None = None
    parallax: float | None = None
    parallax_error: float | None = None
    pmra: float | None = None
    pmra_error: float | None = None
    pmdec: float | None = None
    pmdec_error: float | None = None
    ruwe: float | None = None
    pmra_pmdec_corr: float | None = None
    parallax_pmra_corr: float | None = None
    parallax_pmdec_corr: float | None = None
    gmag: float | None = None
    gmag_error: float | None = None
    bpmag: float | None = None
    bpmag_error: float | None = None
    rpmag: float | None = None
    rpmag_error: float | None = None
    distance_arcsec: float | None = None


def bare_id(raw: str) -> str:
    """The catalogue number in "Gaia DR3 123…", "Gaia DR4 123…" or a bare id."""
    match = _ID_RE.search(raw or '')
    return match.group(1) if match else ''


def _number(value: str | None) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def run_query(adql: str, *, session=None, sleep=time.sleep) -> list[dict[str, str]]:
    """
    Run a synchronous ADQL query; rows as dicts (lower-case column names).
    Waits and retries while the archive answers 429.
    """
    import requests

    http = session or requests
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = http.post(
                TAP_URL,
                data={'REQUEST': 'doQuery', 'LANG': 'ADQL', 'FORMAT': 'csv', 'QUERY': adql},
                timeout=TIMEOUT_S,
            )
        except requests.RequestException as exc:
            raise GaiaArchiveError(f'ESA Gaia archive not reachable: {exc}') from exc
        text = response.text if response.status_code == 200 else ''
        # The queue-full message also comes as an HTML page with status 200.
        busy = response.status_code == 429 or 'maximum number of jobs' in text[:4096]
        if busy:
            if attempt == MAX_ATTEMPTS:
                raise GaiaArchiveBusy(
                    'The ESA Gaia archive is busy (too many queued queries); please try again later.',
                )
            retry_after = _number(response.headers.get('Retry-After'))
            wait = THROTTLED_WAIT_S if not retry_after or retry_after <= 0 else min(retry_after, THROTTLED_WAIT_MAX_S)
            sleep(wait)
            continue
        if response.status_code != 200:
            raise GaiaArchiveError(f'ESA Gaia archive answered HTTP {response.status_code}.')
        return _parse_csv(response, text)
    raise GaiaArchiveError('ESA Gaia archive gave no answer.')   # pragma: no cover


_CSV_HEADER_RE = re.compile(r'^[A-Za-z_][\w]*(,[A-Za-z_][\w]*)*\r?$')


def _parse_csv(response, text: str) -> list[dict[str, str]]:
    """
    Rows of a CSV answer. Anything else the archive sends with status 200
    (an HTML maintenance or error page, a VOTable error document) is reported
    as an archive error instead of being read as CSV.
    """
    content_type = (getattr(response, 'headers', {}) or {}).get('Content-Type', '').lower()
    first_line = text.lstrip('\ufeff').split('\n', 1)[0]
    if 'csv' not in content_type and not _CSV_HEADER_RE.match(first_line):
        logger.warning('ESA Gaia archive sent no CSV (%s): %.300r', content_type or 'no content type', text)
        raise GaiaArchiveError('ESA Gaia archive sent an unexpected answer (no CSV table); please try again later.')
    try:
        reader = csv.DictReader(io.StringIO(text))
        return [{(key or '').strip().lower(): value for key, value in row.items()} for row in reader]
    except csv.Error as exc:
        logger.warning('ESA Gaia archive sent unreadable CSV (%s): %.300r', exc, text)
        raise GaiaArchiveError(f'ESA Gaia archive sent an unreadable table ({exc}).') from exc


def _record(row: dict[str, str]) -> GaiaRecord:
    def num(key):
        return _number(row.get(key))

    return GaiaRecord(
        source_id=bare_id(row.get('source_id', '')),
        ra=num('ra'), dec=num('dec'),
        parallax=num('parallax'), parallax_error=num('parallax_error'),
        pmra=num('pmra'), pmra_error=num('pmra_error'),
        pmdec=num('pmdec'), pmdec_error=num('pmdec_error'),
        ruwe=num('ruwe'),
        pmra_pmdec_corr=num('pmra_pmdec_corr'),
        parallax_pmra_corr=num('parallax_pmra_corr'),
        parallax_pmdec_corr=num('parallax_pmdec_corr'),
        gmag=num('phot_g_mean_mag'), gmag_error=num('phot_g_mean_mag_error'),
        bpmag=num('phot_bp_mean_mag'), bpmag_error=num('phot_bp_mean_mag_error'),
        rpmag=num('phot_rp_mean_mag'), rpmag_error=num('phot_rp_mean_mag_error'),
        distance_arcsec=(num('dist') * 3600.0) if num('dist') is not None else None,
    )


def _id_list(ids) -> list[str]:
    out = []
    for raw in ids:
        number = bare_id(str(raw))
        if number and number not in out:
            out.append(number)
    return out


def resolve_ids(ids, *, query=None) -> dict[str, tuple[str, str]]:
    """
    For DR3 or DR4 ids: id -> (DR4 id, DR3 id or ''). A DR3 id with a probable
    DR4 match maps to it; any other id is taken as a DR4 id (most sources kept
    their id). Only probable matches count; among several the nearest wins.
    """
    query = query or run_query
    ids = _id_list(ids)
    dr4_for_dr3: dict[str, tuple[str, float]] = {}
    dr3_for_dr4: dict[str, tuple[str, float]] = {}
    for start in range(0, len(ids), IDS_PER_QUERY):
        chunk = ','.join(ids[start:start + IDS_PER_QUERY])
        rows = query(
            f'SELECT dr3_source_id, source_id, angular_distance, probable_match FROM {NEIGHBOURHOOD_TABLE} '
            f'WHERE dr3_source_id IN ({chunk}) OR source_id IN ({chunk})',
        )
        for row in rows:
            if str(row.get('probable_match', '')).strip().lower() not in ('true', 't', '1'):
                continue
            dr3, dr4 = bare_id(row.get('dr3_source_id', '')), bare_id(row.get('source_id', ''))
            if not dr3 or not dr4:
                continue
            dist = _number(row.get('angular_distance')) or 0.0
            if dr3 not in dr4_for_dr3 or dist < dr4_for_dr3[dr3][1]:
                dr4_for_dr3[dr3] = (dr4, dist)
            if dr4 not in dr3_for_dr4 or dist < dr3_for_dr4[dr4][1]:
                dr3_for_dr4[dr4] = (dr3, dist)
    resolved = {}
    for number in ids:
        if number in dr4_for_dr3:
            resolved[number] = (dr4_for_dr3[number][0], number)
        else:
            resolved[number] = (number, dr3_for_dr4.get(number, ('', 0.0))[0])
    return resolved


def fetch_records(dr4_ids, *, query=None) -> dict[str, GaiaRecord]:
    """gaia_source rows for DR4 ids, keyed by source_id."""
    query = query or run_query
    ids = _id_list(dr4_ids)
    records: dict[str, GaiaRecord] = {}
    for start in range(0, len(ids), IDS_PER_QUERY):
        chunk = ','.join(ids[start:start + IDS_PER_QUERY])
        for row in query(f'SELECT {_SELECT} FROM {SOURCE_TABLE} WHERE source_id IN ({chunk})'):
            record = _record(row)
            if record.source_id:
                records[record.source_id] = record
    return records


def cone_search(ra: float, dec: float, radius_arcsec: float, *, query=None) -> list[GaiaRecord]:
    """Sources within ``radius_arcsec`` of (ra, dec), nearest first."""
    query = query or run_query
    radius = radius_arcsec / 3600.0
    rows = query(
        f"SELECT {_SELECT}, DISTANCE(POINT('ICRS',ra,dec),POINT('ICRS',{ra:.8f},{dec:.8f})) AS dist "
        f'FROM {SOURCE_TABLE} '
        f"WHERE 1=CONTAINS(POINT('ICRS',ra,dec),CIRCLE('ICRS',{ra:.8f},{dec:.8f},{radius:.8f})) "
        'ORDER BY dist',
    )
    return [_record(row) for row in rows if bare_id(row.get('source_id', ''))]


_IN_LIST_RE = re.compile(r'IN \(([\d,]+)\)')


class PrefetchedArchive:
    """
    A query function for many stars at once (bulk fetch): the DR3/DR4 links
    and gaia_source rows of all known ids are fetched up front in batches of
    IDS_PER_QUERY, and the per-star lookups are answered from them. Queries
    it has not prefetched (cone searches, ids found by them) go to the archive.
    """

    def __init__(self, ids, *, query=None):
        self._query = query or run_query
        ids = _id_list(ids)
        self._link_rows: list[dict[str, str]] = []
        self._source_rows: dict[str, dict[str, str]] = {}
        self._known: set[str] = set()
        if not ids:
            return
        resolved = resolve_ids(ids, query=self._recording_links)
        dr4_ids = _id_list(dr4 for dr4, _dr3 in resolved.values())
        for start in range(0, len(dr4_ids), IDS_PER_QUERY):
            chunk = ','.join(dr4_ids[start:start + IDS_PER_QUERY])
            for row in self._query(f'SELECT {_SELECT} FROM {SOURCE_TABLE} WHERE source_id IN ({chunk})'):
                self._source_rows[bare_id(row.get('source_id', ''))] = row
        self._known = set(ids) | set(dr4_ids)

    def _recording_links(self, adql: str):
        rows = self._query(adql)
        self._link_rows.extend(rows)
        return rows

    def __call__(self, adql: str):
        match = _IN_LIST_RE.search(adql)
        ids = set(match.group(1).split(',')) if match else set()
        if not ids or not ids <= self._known:
            return self._query(adql)
        if NEIGHBOURHOOD_TABLE in adql:
            return [
                row for row in self._link_rows
                if bare_id(row.get('dr3_source_id', '')) in ids or bare_id(row.get('source_id', '')) in ids
            ]
        return [row for sid, row in self._source_rows.items() if sid in ids]
