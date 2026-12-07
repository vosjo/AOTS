"""
Elements of metal-line abundance fits (ASTRA/GAEL grids), as in ASTRA's
fitting/ElementAbundances.cpp.

Abundances are log10 of the particle number relative to *all* particles
(GAEL / ISIS cN_<ELEMENT> convention); ``solar_log_n`` is the solar value in
that convention (the grids' abundances.dat), so [X/H] = value - solar_log_n.
AOTS parameters are named ``ab_<suffix>`` (``ab_fe``), per component.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Element:
    symbol: str          # grid species name, upper case: "FE"
    display: str         # "Fe"
    z: int               # atomic number
    solar_log_n: float   # solar log10 n(X)/n_total
    suffix: str          # "fe" (ASTRA database / star field suffix)

    @property
    def parameter(self) -> str:
        return f'ab_{self.suffix}'


ELEMENTS: tuple[Element, ...] = tuple(Element(*row) for row in (
    ('C', 'C', 6, -4.84, 'c'),
    ('N', 'N', 7, -4.44, 'n'),
    ('O', 'O', 8, -4.34, 'o'),
    ('NE', 'Ne', 10, -5.04, 'ne'),
    ('NA', 'Na', 11, -5.80, 'na'),
    ('MG', 'Mg', 12, -5.24, 'mg'),
    ('AL', 'Al', 13, -6.34, 'al'),
    ('SI', 'Si', 14, -5.54, 'si'),
    ('P', 'P', 15, -6.63, 'p'),
    ('S', 'S', 16, -5.54, 's'),
    ('AR', 'Ar', 18, -5.64, 'ar'),
    ('CA', 'Ca', 20, -5.70, 'ca'),
    ('TI', 'Ti', 22, -6.09, 'ti'),
    ('V', 'V', 23, -7.11, 'v'),
    ('CR', 'Cr', 24, -5.40, 'cr'),
    ('MN', 'Mn', 25, -5.61, 'mn'),
    ('FE', 'Fe', 26, -4.54, 'fe'),
    ('CO', 'Co', 27, -6.05, 'co'),
    ('NI', 'Ni', 28, -4.82, 'ni'),
    ('GE', 'Ge', 32, -7.39, 'ge'),
    ('SR', 'Sr', 38, -7.17, 'sr'),
    ('Y', 'Y', 39, -7.83, 'y'),
    ('ZR', 'Zr', 40, -7.46, 'zr'),
    ('SN', 'Sn', 50, -8.00, 'sn'),
))

BY_SYMBOL = {element.symbol: element for element in ELEMENTS}
BY_PARAMETER = {element.parameter: element for element in ELEMENTS}
ABUNDANCE_PARAMETERS = tuple(element.parameter for element in ELEMENTS)


def element_for_symbol(symbol: str) -> Element | None:
    return BY_SYMBOL.get((symbol or '').strip().upper())


def is_switched_off(value: float) -> bool:
    """ISIS: an abundance of 10 or more means the element is not in the model."""
    return value >= 10
