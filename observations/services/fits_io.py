"""
FITS / file I/O for observations (extracted from model methods).
"""

from collections import OrderedDict

import numpy as np
from astropy.io import fits

from observations.auxil import fileio


def _sanitize_fits_header(header):
    result = OrderedDict()
    for key, value in header.items():
        if (
            key != 'comment'
            and key != 'history'
            and key != ''
            and type(value) is not fits.card.Undefined
        ):
            result[key] = value
    return result


def read_fits_header(file_field, hdu=0):
    try:
        header = fits.getheader(file_field.path, hdu)
        return _sanitize_fits_header(header)
    except Exception:
        return OrderedDict()


def read_specfile_spectrum(specfile):
    return fileio.read_spectrum(specfile.specfile.path, return_header=True)


# Error columns of tabulated spectra (ASTRA import, ESO phase 3, generic tables).
_ERROR_COLUMNS = ('ERR', 'ERROR', 'FLUX_ERR', 'ERR_FLUX', 'FLUX_ERROR', 'SIGMA')


def read_specfile_errors(specfile, n: int):
    """
    1-sigma flux errors of a tabulated spectrum, or None. Accepted only with
    ``n`` values (the flux read by read_specfile_spectrum); SDSS-style inverse
    variance (IVAR) is converted.
    """
    try:
        with fits.open(specfile.specfile.path) as hdul:
            for hdu in hdul[1:]:
                if not isinstance(hdu, fits.BinTableHDU) or hdu.data is None:
                    continue
                names = {name.upper(): name for name in hdu.columns.names}
                column = next((names[key] for key in _ERROR_COLUMNS if key in names), None)
                if column is not None:
                    errors = np.asarray(hdu.data[column], dtype=float).ravel()
                elif 'IVAR' in names:
                    ivar = np.asarray(hdu.data[names['IVAR']], dtype=float).ravel()
                    with np.errstate(divide='ignore', invalid='ignore'):
                        errors = np.where(ivar > 0, 1.0 / np.sqrt(ivar), np.nan)
                else:
                    continue
                if errors.size == n:
                    return errors
    except Exception:
        return None
    return None


def read_lightcurve_flags(lightcurve, n: int):
    """Boolean mask of user-flagged points (USER_FLAG column), or None."""
    try:
        with fits.open(lightcurve.lcfile.path) as hdul:
            for hdu in hdul[1:]:
                if not isinstance(hdu, fits.BinTableHDU) or hdu.data is None:
                    continue
                names = {name.upper(): name for name in hdu.columns.names}
                if 'USER_FLAG' in names:
                    flags = np.asarray(hdu.data[names['USER_FLAG']]).ravel() != 0
                    return flags if flags.size == n and flags.any() else None
    except Exception:
        return None
    return None


def read_lightcurve_magnitudes(lightcurve, n: int | None = None):
    """(magnitudes, errors or None) of a light curve's MAG column, or None without one."""
    try:
        with fits.open(lightcurve.lcfile.path) as hdul:
            for hdu in hdul[1:]:
                if not isinstance(hdu, fits.BinTableHDU) or hdu.data is None:
                    continue
                names = {name.upper(): name for name in hdu.columns.names}
                if 'MAG' not in names:
                    continue
                mag = np.asarray(hdu.data[names['MAG']], dtype=float).ravel()
                if (n is not None and mag.size != n) or not np.isfinite(mag).any():
                    return None
                err = np.asarray(hdu.data[names['MAG_ERR']], dtype=float).ravel() if 'MAG_ERR' in names else None
                return mag, err
    except Exception:
        return None
    return None


def read_specfile_header(specfile, hdu=0):
    return read_fits_header(specfile.specfile, hdu=hdu)


def read_raw_header(rawspecfile, hdu=0):
    return read_fits_header(rawspecfile.rawfile, hdu=hdu)


def read_lightcurve_data(lightcurve):
    return fileio.read_lightcurve(lightcurve.lcfile.path, return_header=True)


def read_lightcurve_header(lightcurve, hdu=0):
    return read_fits_header(lightcurve.lcfile, hdu=hdu)
