"""Write ASTRA spectrum blobs as FITS files."""

from __future__ import annotations

import os
import tempfile

import numpy as np
from astropy.io import fits

from interop.astra_errors import finite_astra_value
from interop.blob_pool import BlobReader


def spectrum_arrays(star_spec: dict, reader: BlobReader) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    wl = np.asarray(reader.get_doubles(star_spec.get('b_wl', -1)), dtype=float)
    flux = np.asarray(reader.get_doubles(star_spec.get('b_flux', -1)), dtype=float)
    err_idx = star_spec.get('b_err', -1)
    err = None
    if err_idx is not None and err_idx >= 0:
        err_arr = reader.get_doubles(err_idx)
        if err_arr:
            err = np.asarray(err_arr, dtype=float)
    return wl, flux, err


# ASTRA co-adds (saved stacks of a star's spectra, derivedKind "coadd") are no
# observations: their epoch is the members' mean. AOTS keeps them as master
# spectra and marks the instrument, so they are never merged with, or taken
# as duplicates of, the exposures they stack.
COADD_KIND = 'coadd'
COADD_SUFFIX = ' (co-add)'


def is_coadd(star_spec: dict) -> bool:
    return star_spec.get('derivedKind') == COADD_KIND


def spectrum_instrument(star_spec: dict) -> str:
    instrument = star_spec.get('instrument') or ''
    return f'{instrument}{COADD_SUFFIX}' if is_coadd(star_spec) else instrument


def _observation_bjd(star_spec: dict) -> float | None:
    time = star_spec.get('time') or {}
    if not isinstance(time, dict):
        return None
    for key, offset in (('bjd', 0.0), ('jd', 0.0), ('mjd', 2400000.5)):
        value = finite_astra_value(time.get(key))
        if value is not None and value > 0:
            return value + offset
    return None


def write_spectrum_fits(
    star_spec: dict,
    reader: BlobReader,
    *,
    output_path: str | None = None,
    ra: float | None = None,
    dec: float | None = None,
    objectname: str = '',
) -> str:
    wl, flux, err = spectrum_arrays(star_spec, reader)
    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix='.fits')
        os.close(fd)

    cols = [fits.Column(name='WAVE', format='D', array=wl), fits.Column(name='FLUX', format='D', array=flux)]
    if err is not None and len(err) == len(wl):
        cols.append(fits.Column(name='ERR', format='D', array=err))
    hdu = fits.BinTableHDU.from_columns(cols)
    hdul = fits.HDUList([fits.PrimaryHDU(), hdu])
    header = hdul[0].header
    instrument = spectrum_instrument(star_spec)
    if instrument:
        header['INSTRUME'] = instrument
    # Spectrum ingestion matches the star by RA/DEC and tells spectra apart by
    # time; without these every spectrum after the first counts as a duplicate.
    if objectname:
        header['OBJECT'] = objectname
    if ra is not None and dec is not None:
        header['RA'] = float(ra)
        header['DEC'] = float(dec)
    bjd = _observation_bjd(star_spec)
    if bjd is not None:
        header['BJD'] = bjd
    exptime = finite_astra_value((star_spec.get('time') or {}).get('exp'))
    if exptime is not None:
        header['EXPTIME'] = exptime
    hdul.writeto(output_path, overwrite=True)
    return output_path
