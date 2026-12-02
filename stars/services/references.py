"""Readable form of ADS bibcodes (YYYYJJJJJVVVVMPPPPA)."""

from __future__ import annotations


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
