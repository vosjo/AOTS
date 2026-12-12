"""
Toomre-diagram reference contours of the thin disk, thick disk and halo.

The Galactic velocity distributions of Anguiano et al. (2020, AJ 160, 43;
chemically selected populations): means, dispersions and, from their
Table 2, the vertex deviation alpha_Rphi and the velocity-ellipsoid tilt
alpha_Rz. In the Toomre plane (V, s = sqrt(U^2 + W^2)) a population's density
is the 3-D Gaussian integrated around the circle of radius s,
p(V, s) = s * integral N(s cos t, V, s sin t) dt; each contour is the
iso-density line enclosing 86.5 % of that density (2 sigma in two
dimensions). The same construction as ASTRA's kinematic contours, so both
programs draw the same curves.

Velocities are galactocentric: AOTS stores ASTRA's heliocentric UVW (U
towards the Galactic centre, no LSR correction); FRAME_SHIFT adds the solar
motion of Schoenrich et al. (2010) and v_LSR = 242 km/s (Irrgang et al. 2013).
"""

from __future__ import annotations

from functools import cache

import numpy as np

FRAME_SHIFT = (11.10, 242.0 + 12.24, 7.25)

POPULATIONS = ('thin', 'thick', 'halo')
# Anguiano et al. (2020), galactocentric [U, V, W] in km/s.
MEAN = {
    'thin': (-0.25, 229.43, 0.02),
    'thick': (-3.04, 191.40, 0.02),
    'halo': (-2.90, -2.30, -5.00),
}
SIGMA = {
    'thin': (37.61, 25.01, 18.63),
    'thick': (64.68, 40.10, 43.60),
    'halo': (165.50, 95.10, 94.10),
}
# Anguiano et al. (2020), Table 2: vertex deviation alpha_Rphi, tilt alpha_Rz [deg].
ALPHA_RPHI = {'thin': -4.01, 'thick': -6.01, 'halo': -2.30}
ALPHA_RZ = {'thin': 1.41, 'thick': 5.16, 'halo': 11.43}

MASS = 1.0 - np.exp(-2.0)   # 2 sigma in two dimensions (86.5 %)


def galactocentric(u: float, v: float, w: float) -> tuple[float, float, float]:
    """Heliocentric UVW (AOTS / ASTRA) -> the galactocentric frame of the contours."""
    return u + FRAME_SHIFT[0], v + FRAME_SHIFT[1], w + FRAME_SHIFT[2]


def _covariance(pop: str) -> np.ndarray:
    s_u, s_v, s_w = SIGMA[pop]
    # tan(2 alpha) = 2 Sigma_ij / (Sigma_ii - Sigma_jj) in (v_R, v_phi, v_z);
    # U = -v_R flips the sign of both cross terms with U.
    cov_rphi = 0.5 * np.tan(2.0 * np.radians(ALPHA_RPHI[pop])) * (s_u ** 2 - s_v ** 2)
    cov_rz = 0.5 * np.tan(2.0 * np.radians(ALPHA_RZ[pop])) * (s_u ** 2 - s_w ** 2)
    return np.array([
        [s_u ** 2, -cov_rphi, -cov_rz],
        [-cov_rphi, s_v ** 2, 0.0],
        [-cov_rz, 0.0, s_w ** 2],
    ])


def _density(pop: str, v: np.ndarray, s: np.ndarray, n_theta: int = 96) -> np.ndarray:
    """Toomre-plane density p(V, s) on a grid (v along axis 0, s along axis 1)."""
    mean = np.asarray(MEAN[pop])
    cov = _covariance(pop)
    inv = np.linalg.inv(cov)
    norm = (2.0 * np.pi) ** -1.5 / np.sqrt(np.linalg.det(cov))
    theta = 2.0 * np.pi * np.arange(n_theta) / n_theta
    vv = v[:, None, None]
    ss = s[None, :, None]
    du = ss * np.cos(theta) - mean[0]
    dv = vv - mean[1]
    dw = ss * np.sin(theta) - mean[2]
    q = (
        inv[0, 0] * du * du + inv[1, 1] * dv * dv + inv[2, 2] * dw * dw
        + 2.0 * (inv[0, 1] * du * dv + inv[0, 2] * du * dw + inv[1, 2] * dv * dw)
    )
    return norm * s[None, :] * np.exp(-0.5 * q).sum(axis=2) * (2.0 * np.pi / n_theta)


@cache
def toomre_contour(pop: str, n_v: int = 241, n_grid: int = 360) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Closed outline (V, s) of the population's 86.5 % iso-density contour."""
    s_u, s_v, s_w = SIGMA[pop]
    mean = MEAN[pop]
    v_lo, v_hi = mean[1] - 5.0 * s_v, mean[1] + 5.0 * s_v
    s_max = float(np.hypot(mean[0], mean[2]) + 5.0 * (s_u + s_w))

    # Density level whose super-level set holds MASS of the probability.
    v_cells = v_lo + (np.arange(n_grid) + 0.5) * (v_hi - v_lo) / n_grid
    s_cells = (np.arange(n_grid) + 0.5) * s_max / n_grid
    grid = _density(pop, v_cells, s_cells)
    cell = (v_hi - v_lo) / n_grid * s_max / n_grid
    ordered = np.sort(grid.ravel())[::-1]
    level = ordered[np.searchsorted(np.cumsum(ordered) * cell, MASS)]

    # For each V the density is above the level on one interval of s.
    v_rows = v_lo + (v_hi - v_lo) * np.arange(n_v) / (n_v - 1)
    s_fine = np.linspace(0.0, s_max, 4 * n_grid + 1)[1:]
    rows = _density(pop, v_rows, s_fine)
    upper, lower, vs = [], [], []
    for i, v in enumerate(v_rows):
        above = np.flatnonzero(rows[i] >= level)
        if not above.size:
            continue
        first, last = above[0], above[-1]

        def crossing(inside, outside, row=rows[i]):
            if outside < 0 or outside >= row.size:
                return s_fine[inside]
            a, b = row[inside] - level, row[outside] - level
            t = a / (a - b) if a != b else 0.0
            return s_fine[inside] + t * (s_fine[outside] - s_fine[inside])

        vs.append(v)
        lower.append(crossing(first, first - 1) if first > 0 else 0.0)
        upper.append(crossing(last, last + 1))
    xs = vs + vs[::-1] + vs[:1]
    ys = upper + lower[::-1] + upper[:1]
    return tuple(float(x) for x in xs), tuple(float(y) for y in ys)
