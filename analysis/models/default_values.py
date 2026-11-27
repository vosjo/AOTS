import numpy as np

from analysis.parameter_aliases import STORED_PARAMETER_ALIASES, stored_parameter_lookup_names

# -- Method related constants
GENERIC = 'gen'
SED = 'sed'
PLOT_CHOISES = (
    (GENERIC, 'Generic'),
    (SED, 'SED hdf5'),)

# -- PARAMETER related constants

SYSTEM = 0
PRIMARY = 1
SECONDARY = 2
CBDISK = 5
COMPONENT_CHOICES = (
    (SYSTEM, 'System'),
    (PRIMARY, 'Primary'),
    (SECONDARY, 'Secondary'),
    (CBDISK, 'Circumbinary Disk'),)

# SYSTEM_PARAMETERS = ['p', 't0', 'e', 'omega', 'ebv']
STELLAR_PARAMETERS = [PRIMARY, SECONDARY]

# -- PARAMETER rounding
PARAMETER_DECIMALS = {
    'teff': 0,
    'logg': 2,
    'rad': 2,
    'ebv': 3,
    'z': 2,
    'mh': 2,
    'vmicro': 1,
    'vrot': 0,
    'he': 2,
    'rrel': 3,
    'vscale': 1,
    'ebv_sfd': 3,
    'logtheta': 2,
    'ruwe': 2,
    'delta_rv': 1,
    'logp': 1,
    'rv_mean': 1,
    'dilution': 2,
    'p': 3,
    't0': 3,
    'e': 3,
    'omega': 2,
    'incl': 1,
    'K': 2,
    'v0': 2,
}

#   Derived parameter base names (display metadata in parameter_labels.py)
DERIVED_PARAMETER_NAMES = ('q', 'msini', 'asini', 'r', 'm', 'mmin', 'mcomp', 'mdyn', 'a')

#   Default parameters and corresponding default units
DEFAULT_PARAMETERS = {
    'e': '',
    'k1': 'km/s',
    'k2': 'km/s',
    'omega': 'deg',
    'incl': 'deg',
    'p': 'd',
    't0': 'd',
    'v01': 'km/s',
    'v02': 'km/s',
    'L': 'solLum',
    'd': 'pc',
    'ebv': 'mag',
    'rad': 'solRad',
    'm': 'solMass',
    'teff': 'K',
    'logg': 'dex',
    'z': 'dex',
    'mh': 'dex',            # overall metallicity [M/H] (ASTRA/SYNTHE "metal"), not [Fe/H]
    'vmicro': 'km/s',
    'vrot': 'km/s',
    'dilution': '',
    'he': 'dex',            # log n(He)/n(H)
    'rrel': '',             # radius relative to the semi-major axis, R/a (LC fits)
    'vscale': 'km/s',       # light-curve velocity scale K1 + K2
    'ebv_sfd': 'mag',       # E(B-V) of the SFD dust map along the line of sight
    'logtheta': '',         # log angular diameter (SED fits)
    'ruwe': '',             # Gaia astrometric renormalised unit weight error
    'delta_rv': 'km/s',     # RV range of the primary's measurements
    'logp': '',             # log false-alarm probability of a constant RV
    'rv_mean': 'km/s',      # mean RV of the primary's measurements
}

#   Parameter aliases
PARAMETER_ALIASES = {
    # 'L': ['L*', 'Lstar'],         #   Example
    'v01': ['v', 'v0'],
    'k1': ['k'],
    't0': ['t'],
    'logg': ['log_g'],
    'z': ['met'],
    'mh': ['metal'],
    'vrot': ['vsini'],
    'vmicro': ['micro', 'xi'],
}

#   Unit aliases
UNIT_ALIASES = {
    'solRad': ['Rsol'],
    'solLum': ['Lsol'],
    'solMass': ['Msol', 'Msun', 'M_sun'],
}


def canonical_parameter_base(name: str) -> str:
    """Map legacy/alias parameter names to their canonical base (e.g. ``met`` → ``z``)."""
    base, _component = split_parameter_name(name)
    if base in DEFAULT_PARAMETERS or base in PARAMETER_DECIMALS or base in PARAMETER_ORDER:
        return base
    for canonical, aliases in PARAMETER_ALIASES.items():
        canonical_base, _ = split_parameter_name(canonical)
        if base.lower() == canonical_base.lower():
            return canonical_base
        if base.lower() in (alias.lower() for alias in aliases):
            return canonical_base
    return base


def split_parameter_name(name):
    # Epoch T0 is a single parameter name; trailing 0 is not a component suffix.
    if name.lower() == 't0':
        return 't0', 0
    if name[-1] in ['0', '1', '2']:
        component = int(name[-1])
        name = name[:-1]
    else:
        component = 0
    return name, component


def round_value(value, name=None, error=None):
    """
    Rounds a value based on the parameter name
    """

    # try to round based on the number of significant digits in the error if possible
    if error is not None and error != 0:
        sd = -1 * np.floor(np.log10(abs(error))) + 1
        value = np.round(value, int(sd))

        if sd <= 0:
            return int(value)
        else:
            return value

    # else round based on the type of parameter
    if name is not None:
        name, component = split_parameter_name(name)
        name = canonical_parameter_base(name)

        decimals = PARAMETER_DECIMALS.get(name, 3)
        if decimals > 0:
            return np.round(value, decimals)
        else:
            return int(value)

    # is no name or error is given, round to 3 decimals by default
    return np.round(value, 3)


# Errors differing by at most this fraction are shown as one ± error (the same
# tolerance ASTRA interop uses to decide whether to write ErrUp/ErrDown).
NEARLY_SYMMETRIC_REL_TOL = 0.10


def errors_nearly_symmetric(error_l, error_u):
    largest = max(abs(error_l or 0), abs(error_u or 0))
    return largest <= 0 or abs((error_l or 0) - (error_u or 0)) <= NEARLY_SYMMETRIC_REL_TOL * largest


def rounding_error(error_l, error_u):
    """Smaller positive error: a large upper error must not coarsen the value."""
    errors = [e for e in (error_l, error_u) if e and e > 0]
    return min(errors) if errors else None


# Shown instead of an error for parameters held fixed in a fit.
FIXED_ERROR_DISPLAY = 'fixed'


def format_errors(error_l, error_u, name=None):
    """'± e' for (nearly) symmetric errors, else '+u/−l', rounded to the smaller error."""
    err = rounding_error(error_l, error_u)
    if errors_nearly_symmetric(error_l, error_u):
        return f'± {round_value(((error_l or 0) + (error_u or 0)) / 2, name, err)}'
    return f'+{round_value(error_u or 0, name, err)}/−{round_value(error_l or 0, name, err)}'


def format_value_with_errors(value, error_l, error_u, name=None, *, fixed=False):
    """'v ± e' or 'v +u/−l' (see format_errors); 'v (fixed)' for a value held fixed in a fit."""
    if fixed:
        return f'{round_value(value, name)} ({FIXED_ERROR_DISPLAY})'
    rounded = round_value(value, name, rounding_error(error_l, error_u))
    return f'{rounded} {format_errors(error_l, error_u, name)}'


# -- PARAMETER sorting
PARAMETER_ORDER = {
    'p': 0,
    't0': 1,
    'e': 2,
    'omega': 3,
    'incl': 3,
    'K': 4,
    'v0': 5,

    'teff': 10,
    'logg': 11,
    'rad': 12,
    'm': 12,
    'ebv': 13,
    'z': 14,
    'mh': 14,
    'vmicro': 15,
    'vrot': 16,
    'dilution': 17,
}


def parameter_order(name):
    """
    returns the parameter order based on its name
    """
    base = canonical_parameter_base(name)
    if base in PARAMETER_ORDER:
        return PARAMETER_ORDER[base]
    else:
        return 20
