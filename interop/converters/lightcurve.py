"""Convert ASTRA lightcurve blobs to FITS."""

from __future__ import annotations

import os
import tempfile

import numpy as np
from astropy.io import fits

from interop.blob_pool import BlobReader
from interop.lc_time import bjd_to_native_time

# FITS column of user-flagged points (1 = flagged), read by fits_io.read_lightcurve_flags.
USER_FLAG_COLUMN = 'USER_FLAG'
# Magnitudes with errors (fits_io.read_lightcurve_magnitudes) and ASTRA's quality flag.
MAG_COLUMN = 'MAG'
MAG_ERR_COLUMN = 'MAG_ERR'
QUALITY_COLUMN = 'QUALITY'


def lightcurve_filter_groups(lc_obj: dict, reader: BlobReader) -> list[tuple[str, np.ndarray | None]]:
    """
    Split an ASTRA light curve into its filters.

    ASTRA keeps one curve per source (e.g. ATLAS) with a filter index per
    point (``b_fidx``); AOTS stores one light curve per filter. Returns
    ``(filter, point indices)`` pairs; indices are None for a single-filter
    curve, which is kept whole.
    """
    filters = [str(name) for name in lc_obj.get('filters') or []]
    fidx = np.frombuffer(reader.get_bytes(lc_obj.get('b_fidx', -1)), dtype=np.uint8)
    if len(filters) <= 1 or not len(fidx):
        return [(filters[0] if filters else '', None)]
    groups = []
    for i, name in enumerate(filters):
        indices = np.flatnonzero(fidx == i)
        if indices.size:
            groups.append((name, indices))
    return groups


def write_lightcurve_fits(
    lc_obj: dict,
    reader: BlobReader,
    *,
    output_path: str | None = None,
    indices: np.ndarray | None = None,
    source: str = '',
    ra: float | None = None,
    dec: float | None = None,
    objectname: str = '',
) -> str:
    def _points(blob_key: str) -> np.ndarray:
        values = np.asarray(reader.get_doubles(lc_obj.get(blob_key, -1)), dtype=float)
        return values[indices] if indices is not None and len(values) else values

    bjd = _points('b_bjd')
    flux = _points('b_flux')
    ferr = _points('b_ferr')
    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix='.fits')
        os.close(fd)

    if len(bjd):
        time = bjd_to_native_time(bjd)
    else:
        time = _points('b_val')
    cols = [
        fits.Column(name='TIME', format='D', array=time),
        fits.Column(name='PDCSAP_FLUX', format='D', array=flux),
    ]
    if len(ferr) == len(flux):
        cols.append(fits.Column(name='PDCSAP_FLUX_ERR', format='D', array=ferr))
    # Points the ASTRA user flagged (excluded from fits); written only when used.
    uflag = np.frombuffer(reader.get_bytes(lc_obj.get('b_uflag', -1)), dtype=np.uint8)
    if indices is not None and len(uflag):
        uflag = uflag[indices]
    if len(uflag) == len(flux) and uflag.any():
        cols.append(fits.Column(name=USER_FLAG_COLUMN, format='B', array=(uflag > 0).astype(np.uint8)))
    # Magnitudes (e.g. ATLAS) where ASTRA has them, and its quality flag (kept, not shown yet).
    mag, merr, qual = _points('b_mag'), _points('b_merr'), _points('b_qual')
    if len(mag) == len(flux) and np.isfinite(mag).any():
        cols.append(fits.Column(name=MAG_COLUMN, format='D', array=mag))
        if len(merr) == len(flux):
            cols.append(fits.Column(name=MAG_ERR_COLUMN, format='D', array=merr))
    if len(qual) == len(flux) and np.nan_to_num(qual).any():
        cols.append(fits.Column(name=QUALITY_COLUMN, format='J', array=np.nan_to_num(qual).astype(np.int32)))
    hdu = fits.BinTableHDU.from_columns(cols)
    primary = fits.PrimaryHDU()
    # Light curve ingestion matches the star by RA/DEC and finds duplicates by
    # position, epoch and instrument; without these every curve lands on a new
    # unnamed star at (0, 0) and the second one counts as a duplicate.
    header = primary.header
    if source:
        header['INSTRUME'] = source
    if objectname:
        header['OBJECT'] = objectname
    if ra is not None and dec is not None:
        header['RA'] = float(ra)
        header['DEC'] = float(dec)
    finite_bjd = bjd[np.isfinite(bjd)]
    if finite_bjd.size:
        header['BJD'] = float(0.5 * (finite_bjd.min() + finite_bjd.max()))
    fits.HDUList([primary, hdu]).writeto(output_path, overwrite=True)
    return output_path
