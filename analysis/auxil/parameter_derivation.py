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

# { Decorator functions

def averageParameter(func):
    def func_wrapper(*args, **kwargs):

        new_args = []
        for arg in args:
            if hasattr(arg, 'value') and hasattr(arg, 'error'):
                new_args.append(np.random.normal(arg.value, arg.error, 512))
            elif isinstance(arg, tuple) and len(arg) == 2:
                new_args.append(np.random.normal(arg[0], arg[1], 512))
            else:
                new_args.append(arg)
        new_args = tuple(new_args)

        value = func(*new_args, **kwargs)

        if hasattr(value, '__iter__') and len(value) > 1:
            return np.average(value), np.std(value)
        else:
            return value, 0.0

    return func_wrapper


# }

# MASS RATIO
# ===================================================

@averageParameter
def q(k1, k2):
    """
    Calculate the mass ratio
    """
    k1, k2 = np.abs(k1), np.abs(k2)
    return k1 / k2


def parameters_for_q(dpar, **kwargs):
    """
    Mass ratio is calculated from the two amplitudes K1 and K2
    """
    return ['k', 'k'], [1, 2]


def calculate_q(dpar, *args, **kwargs):
    """
    Mass ratio is just K2 / K1
    """

    k1 = _linked_source(dpar, 'k', 1)
    k2 = _linked_source(dpar, 'k', 2)

    q_, eq_ = q(k1, k2)

    dpar.value = q_
    dpar.error = eq_


# REDUCED MASS
# ===================================================

@averageParameter
def msini(p, e, k1, k2):
    """
    Calculate reduced mass for the component belonging to k1,
    to calculate for the other component, reverce k1 and k2.
    """
    k1, k2 = np.abs(k1), np.abs(k2)
    msini = (1.0361e-7) * (1 - e ** 2) ** (3 / 2) * (k1 + k2) ** 2 * p * k1

    return msini


def parameters_for_msini(dpar, **kwargs):
    """
    Msini is calculated from the two amplitudes K1 and K2 and period
    """
    return ['k', 'k', 'p', 'e'], [1, 2, 0, 0]


def calculate_msini(dpar, *args, **kwargs):
    """
    Msini = (1.0361e-7) * (1-e**2)**(3/2) * (k1+k2)**2 * k2 * P
    """

    k1 = _linked_source(dpar, 'k', 1)
    k2 = _linked_source(dpar, 'k', 2)
    p = _linked_source(dpar, 'p', 0)
    e = _linked_source(dpar, 'e', 0)

    val, err = msini(p, e, k1, k2) if dpar.component == 1 else msini(p, e, k2, k1)

    dpar.value = val
    dpar.error = err
    dpar.unit = 'Msol'


# REDUCED separation
# ===================================================

@averageParameter
def asini(p, e, k):
    """
    Calculate the reduced semi major axis for the component belonging to k
    """
    k = np.abs(k)
    asini = (1.9758e-2) * np.sqrt(1 - e ** 2) * k * p

    return asini


def parameters_for_asini(dpar, **kwargs):
    """
    asini is calculated from K, period, and eccentricity for one component.
    """
    c = dpar.component
    return ['k', 'p', 'e'], [c, 0, 0]


def calculate_asini(dpar, *args, **kwargs):
    """
    asini = (1.9758e-2) * np.sqrt(1-e**2) * K * P
    """
    c = dpar.component

    k = _linked_source(dpar, 'k', c)
    p = _linked_source(dpar, 'p', 0)
    e = _linked_source(dpar, 'e', 0)

    val, err = asini(p, e, k)

    dpar.value = val
    dpar.error = err
    dpar.unit = 'Rsol'


# MINIMUM COMPANION MASS
# ===================================================

def mass_function(p, e, k1):
    """Mass function f(M) in Msol from K1 (km/s), P (d) and e."""
    return 1.0361e-7 * (1 - e ** 2) ** 1.5 * np.abs(k1) ** 3 * p


def companion_mass(f, m1, sini=1.0):
    """
    Solve M2^3 sin^3 i = f (M1 + M2)^2 for M2 (Msol), element-wise.

    The fixed-point iteration M2 = cbrt(f' (M1 + M2)^2) contracts towards the
    root, Newton then polishes; Newton alone overshoots for massive companions
    (same scheme as ASTRA's SummaryPanel::solveCompanionMass).
    """
    fp = np.asarray(f, dtype=float) / sini ** 3
    m1 = np.asarray(m1, dtype=float)
    m2 = np.cbrt(fp * m1 ** 2)
    for _ in range(200):
        m2 = np.cbrt(fp * (m1 + m2) ** 2)
    for _ in range(5):
        total = m1 + m2
        m2 = m2 - (m2 ** 3 - fp * total ** 2) / (3 * m2 ** 2 - 2 * fp * total)
    return m2


def parameters_for_mmin(dpar, **kwargs):
    """
    The minimum companion mass needs the primary's orbit (K1, P, e) and its mass.
    """
    return ['k', 'p', 'e', 'm'], [1, 0, 0, 1]


def calculate_mmin(dpar, *args, **kwargs):
    """
    M2,min from the mass function with sin i = 1 (SB1 view; SB2 also gives msini).

    The value uses the central inputs; the error is the spread of Monte-Carlo
    samples with positive masses, so a broad M1 does not bias the value.
    """
    k1 = _linked_source(dpar, 'k', 1)
    p = _linked_source(dpar, 'p', 0)
    e = _linked_source(dpar, 'e', 0)
    m1 = _linked_source(dpar, 'm', 1)

    value = companion_mass(mass_function(p.value, e.value, k1.value), m1.value)
    samples = [np.random.normal(x.value, x.error, 512) for x in (k1, p, e, m1)]
    ok = (samples[1] > 0) & (samples[2] >= 0) & (samples[2] < 1) & (samples[3] > 0)
    spread = companion_mass(
        mass_function(samples[1][ok], samples[2][ok], samples[0][ok]), samples[3][ok],
    )

    dpar.value = float(value)
    dpar.error = float(np.std(spread)) if spread.size > 1 else 0.0
    dpar.unit = 'Msol'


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

    M = _linked_source(dpar, 'm', dpar.component)
    g = _linked_source(dpar, 'logg', dpar.component)

    G = 6.673839999999998e-05
    M = np.random.normal(M.value, M.error, 512)
    g = np.random.normal(g.value, g.error, 512)
    r = np.sqrt(G * M * 1.988547e+30 / 10 ** g) / 69550800000.0

    dpar.value = np.average(r)
    dpar.error = np.std(r)
    dpar.unit = 'Rsol'
