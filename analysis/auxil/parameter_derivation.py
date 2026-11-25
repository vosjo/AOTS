import numpy as np

from analysis.models import Parameter


def _consensus_on_star(star, name, component):
    """Consensus parameter for a star (policy-resolved cache row)."""
    from analysis.services.parameter_consensus import get_consensus_parameter

    p = get_consensus_parameter(star, name, component)
    if p is None:
        raise Parameter.DoesNotExist
    return p


def _linked_source(dpar, name, component):
    return dpar.source_parameters.filter(
        name__iexact=name,
        component=component,
    ).get()


# { Main functions to be called from the Parameter Class

def find_parameters(dpar, **kwargs):
    """
    Searches for necessary parameters to calculate the derived parameter and
    add those parameters to the source parameters
    """

    fname = 'parameters_for_' + dpar.name

    if fname not in globals():
        return False

    names, components = globals()[fname](dpar, **kwargs)

    try:
        for n, c in zip(names, components, strict=False):
            p = _consensus_on_star(dpar.star, n, c)
            dpar.source_parameters.add(p)
        return True
    except Exception:
        return False


def calculate(dpar, *args, **kwargs):
    """
    Calculates the parameter
    """

    fname = 'calculate_' + dpar.name

    if fname in globals():
        return globals()[fname](dpar, **kwargs)


# }


# { Error propagation

# Samples per propagation; the fixed seed keeps values stable when a derived
# parameter is recalculated without its inputs changing.
N_SAMPLES = 4000
_SEED = 20261125
# 1-sigma percentiles of a normal distribution.
_PERCENTILES = (15.865525, 84.134475)


def _split_normal(param, n, rng):
    """Samples below the value spread with error_l, above with error_u."""
    z = rng.standard_normal(n)
    return param.value + np.where(z < 0, z * (param.error_l or 0), z * (param.error_u or 0))


def propagate(func, inputs, *, positive=(), unit_interval=(), angles=()):
    """
    Value and asymmetric errors of ``func(**inputs)`` for Parameter inputs.

    The value is ``func`` at the inputs' values. Each input is sampled from a
    split normal (its own lower and upper error); the errors are the distances
    from the value to the 16th/84th percentiles of the results. Samples outside
    the physical domain are dropped: ``positive`` inputs must be > 0,
    ``unit_interval`` ones in [0, 1) (eccentricity), ``angles`` in (0, 180) deg.

    Returns (value, error_l, error_u).
    """
    with np.errstate(invalid='ignore', divide='ignore'):
        value = float(func(**{name: p.value for name, p in inputs.items()}))
    if not np.isfinite(value):
        raise ValueError('derived value is not finite for these inputs')
    rng = np.random.default_rng(_SEED)
    samples = {name: _split_normal(p, N_SAMPLES, rng) for name, p in inputs.items()}
    ok = np.ones(N_SAMPLES, dtype=bool)
    for name in positive:
        ok &= samples[name] > 0
    for name in unit_interval:
        ok &= (samples[name] >= 0) & (samples[name] < 1)
    for name in angles:
        ok &= (samples[name] > 0) & (samples[name] < 180)
    with np.errstate(invalid='ignore', divide='ignore'):
        results = np.asarray(func(**{name: s[ok] for name, s in samples.items()}), dtype=float)
    results = results[np.isfinite(results)]
    if results.size < 2:
        return value, 0.0, 0.0
    low, high = np.percentile(results, _PERCENTILES)
    return value, max(value - low, 0.0), max(high - value, 0.0)


def _store(dpar, result, unit=''):
    dpar.value, dpar.error_l, dpar.error_u = result
    dpar.unit = unit


# }

# Physical constants for the orbit formulas (K in km/s, P in days).
MASS_FUNCTION_CONST = 1.0361e-7     # Msol
SEMI_AXIS_CONST = 1.9758e-2         # Rsol


def _sin_i(incl):
    return np.sin(np.radians(incl))


# MASS RATIO
# ===================================================

def q(k1, k2):
    """Mass ratio q = M2/M1 = K1/K2."""
    return np.abs(k1) / np.abs(k2)


def parameters_for_q(dpar, **kwargs):
    """
    Mass ratio is calculated from the two amplitudes K1 and K2
    """
    return ['k', 'k'], [1, 2]


def calculate_q(dpar, *args, **kwargs):
    k1 = _linked_source(dpar, 'k', 1)
    k2 = _linked_source(dpar, 'k', 2)
    _store(dpar, propagate(q, {'k1': k1, 'k2': k2}))


# REDUCED MASS
# ===================================================

def msini(p, e, k1, k2):
    """
    M sin^3 i of the component belonging to k1 (swap k1 and k2 for the other).
    """
    k1, k2 = np.abs(k1), np.abs(k2)
    return MASS_FUNCTION_CONST * (1 - e ** 2) ** 1.5 * (k1 + k2) ** 2 * p * k2


def parameters_for_msini(dpar, **kwargs):
    """
    Msini is calculated from the two amplitudes K1 and K2 and period
    """
    return ['k', 'k', 'p', 'e'], [1, 2, 0, 0]


def _component_amplitudes(dpar):
    """(own K, other K) for the derived parameter's component."""
    k1 = _linked_source(dpar, 'k', 1)
    k2 = _linked_source(dpar, 'k', 2)
    return (k1, k2) if dpar.component == 1 else (k2, k1)


def calculate_msini(dpar, *args, **kwargs):
    own, other = _component_amplitudes(dpar)
    inputs = {
        'p': _linked_source(dpar, 'p', 0),
        'e': _linked_source(dpar, 'e', 0),
        'k1': own,
        'k2': other,
    }
    _store(dpar, propagate(msini, inputs, positive=('p',), unit_interval=('e',)), 'Msol')


# REDUCED separation
# ===================================================

def asini(p, e, k):
    """a sin i of the component belonging to k."""
    return SEMI_AXIS_CONST * np.sqrt(1 - e ** 2) * np.abs(k) * p


def parameters_for_asini(dpar, **kwargs):
    """
    asini is calculated from K, period, and eccentricity for one component.
    """
    c = dpar.component
    return ['k', 'p', 'e'], [c, 0, 0]


def calculate_asini(dpar, *args, **kwargs):
    c = dpar.component
    inputs = {
        'p': _linked_source(dpar, 'p', 0),
        'e': _linked_source(dpar, 'e', 0),
        'k': _linked_source(dpar, 'k', c),
    }
    _store(dpar, propagate(asini, inputs, positive=('p',), unit_interval=('e',)), 'Rsol')


# MINIMUM AND TRUE COMPANION MASS
# ===================================================

def mass_function(p, e, k1):
    """Mass function f(M) in Msol from K1 (km/s), P (d) and e."""
    return MASS_FUNCTION_CONST * (1 - e ** 2) ** 1.5 * np.abs(k1) ** 3 * p


def companion_mass(f, m1, sini=1.0):
    """
    Solve M2^3 sin^3 i = f (M1 + M2)^2 for M2 (Msol), element-wise.

    The fixed-point iteration M2 = cbrt(f' (M1 + M2)^2) contracts towards the
    root, Newton then polishes; Newton alone overshoots for massive companions
    (same scheme as ASTRA's SummaryPanel::solveCompanionMass).
    """
    fp = np.asarray(f, dtype=float) / np.asarray(sini, dtype=float) ** 3
    m1 = np.asarray(m1, dtype=float)
    m2 = np.cbrt(fp * m1 ** 2)
    for _ in range(200):
        m2 = np.cbrt(fp * (m1 + m2) ** 2)
    for _ in range(5):
        total = m1 + m2
        m2 = m2 - (m2 ** 3 - fp * total ** 2) / (3 * m2 ** 2 - 2 * fp * total)
    return m2


def _companion_inputs(dpar):
    return {
        'p': _linked_source(dpar, 'p', 0),
        'e': _linked_source(dpar, 'e', 0),
        'k1': _linked_source(dpar, 'k', 1),
        'm1': _linked_source(dpar, 'm', 1),
    }


def parameters_for_mmin(dpar, **kwargs):
    """
    The minimum companion mass needs the primary's orbit (K1, P, e) and its mass.
    """
    return ['k', 'p', 'e', 'm'], [1, 0, 0, 1]


def calculate_mmin(dpar, *args, **kwargs):
    """M2,min from the mass function with sin i = 1 (SB1 view; SB2 also gives msini)."""
    def mmin(p, e, k1, m1):
        return companion_mass(mass_function(p, e, k1), m1)

    _store(dpar, propagate(
        mmin, _companion_inputs(dpar), positive=('p', 'm1'), unit_interval=('e',),
    ), 'Msol')


def parameters_for_mcomp(dpar, **kwargs):
    """The true companion mass adds the orbital inclination to mmin's inputs."""
    return ['k', 'p', 'e', 'm', 'incl'], [1, 0, 0, 1, 0]


def calculate_mcomp(dpar, *args, **kwargs):
    """True companion mass M2 from the mass function, M1 and the inclination."""
    def mcomp(p, e, k1, m1, incl):
        return companion_mass(mass_function(p, e, k1), m1, _sin_i(incl))

    inputs = dict(_companion_inputs(dpar), incl=_linked_source(dpar, 'incl', 0))
    _store(dpar, propagate(
        mcomp, inputs, positive=('p', 'm1'), unit_interval=('e',), angles=('incl',),
    ), 'Msol')


# DYNAMICAL MASSES AND SEPARATION (SB2 + INCLINATION)
# ===================================================

def parameters_for_mdyn(dpar, **kwargs):
    """Dynamical mass: M sin^3 i inputs plus the orbital inclination."""
    return ['k', 'k', 'p', 'e', 'incl'], [1, 2, 0, 0, 0]


def calculate_mdyn(dpar, *args, **kwargs):
    """M = M sin^3 i / sin^3 i for the derived parameter's component."""
    def mdyn(p, e, k1, k2, incl):
        return msini(p, e, k1, k2) / _sin_i(incl) ** 3

    own, other = _component_amplitudes(dpar)
    inputs = {
        'p': _linked_source(dpar, 'p', 0),
        'e': _linked_source(dpar, 'e', 0),
        'k1': own,
        'k2': other,
        'incl': _linked_source(dpar, 'incl', 0),
    }
    _store(dpar, propagate(
        mdyn, inputs, positive=('p',), unit_interval=('e',), angles=('incl',),
    ), 'Msol')


def parameters_for_a(dpar, **kwargs):
    """The relative orbit needs both amplitudes and the inclination."""
    return ['k', 'k', 'p', 'e', 'incl'], [1, 2, 0, 0, 0]


def calculate_a(dpar, *args, **kwargs):
    """Semi-major axis of the relative orbit, a = (a1 sin i + a2 sin i) / sin i."""
    def a(p, e, k1, k2, incl):
        return (asini(p, e, k1) + asini(p, e, k2)) / _sin_i(incl)

    inputs = {
        'p': _linked_source(dpar, 'p', 0),
        'e': _linked_source(dpar, 'e', 0),
        'k1': _linked_source(dpar, 'k', 1),
        'k2': _linked_source(dpar, 'k', 2),
        'incl': _linked_source(dpar, 'incl', 0),
    }
    _store(dpar, propagate(
        a, inputs, positive=('p',), unit_interval=('e',), angles=('incl',),
    ), 'Rsol')


# RADIUS
# ===================================================

def parameters_for_r(dpar, **kwargs):
    """
    Radius is derived from the mass and the surface gravity
    """
    c = dpar.component
    return ['m', 'logg'], \
        [c, c]


def calculate_r(dpar, *args, **kwargs):
    """
    radius is calculate as sqrt(G M / g)
    """
    def r(m, logg):
        G = 6.673839999999998e-05
        return np.sqrt(G * m * 1.988547e+30 / 10 ** logg) / 69550800000.0

    inputs = {
        'm': _linked_source(dpar, 'm', dpar.component),
        'logg': _linked_source(dpar, 'logg', dpar.component),
    }
    _store(dpar, propagate(r, inputs, positive=('m',)), 'Rsol')
