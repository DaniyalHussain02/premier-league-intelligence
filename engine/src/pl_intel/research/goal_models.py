"""Bounded research-only attack–defence and Dixon–Coles models."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from math import fsum, log

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

from pl_intel.backtest import Probabilities
from pl_intel.poisson import scoreline_distribution
from pl_intel.research.historical_import import ResearchMatch

MIN_RATE = 0.05
MAX_RATE = 8.0
RATE_SPAN = log(MAX_RATE / MIN_RATE)
# Choose the logistic scale so d(log rate)/d(eta) is one at saturation midpoint.
RATE_SLOPE = 4 / RATE_SPAN
RHO_VALUES = (0.0, -0.10, -0.05, 0.01)
MAX_ITERATIONS = 150
MAX_EVALUATIONS = 300


class FitFailed(ValueError):
    """A configuration cannot produce a valid fit."""


@dataclass(frozen=True)
class GoalConfig:
    penalty: int
    rho: float = 0.0
    half_life: int | None = None

    def __post_init__(self) -> None:
        if self.penalty not in (1, 4, 16) or self.rho not in RHO_VALUES:
            raise ValueError("Unsupported goal model penalty or correlation")
        if self.half_life not in (None, 180, 365):
            raise ValueError("Unsupported half-life")


@dataclass(frozen=True)
class GoalFit:
    clubs: tuple[str, ...]
    coefficients: tuple[float, ...]


def _rates(eta):
    """Smoothly bound the log-rate and return its derivative in eta."""
    fraction = expit(RATE_SLOPE * eta)
    rate = np.clip(np.exp(log(MIN_RATE) + RATE_SPAN * fraction), MIN_RATE, MAX_RATE)
    return rate, RATE_SPAN * RATE_SLOPE * fraction * (1 - fraction)


def _correction(home, away, hg, ag, rho):
    low_home, low_away = hg == 0, ag == 0
    zero = low_home & low_away
    home_only = (hg == 1) & low_away
    away_only = low_home & (ag == 1)
    draw = (hg == 1) & (ag == 1)
    delta_home = np.where(zero, -home * away * rho, np.where(away_only, home * rho, 0))
    delta_away = np.where(zero, -home * away * rho, np.where(home_only, away * rho, 0))
    factor = 1 + delta_home + np.where(home_only, delta_away, np.where(draw, -rho, 0))
    if not np.all(np.isfinite(factor) & (factor > 0)):
        raise FitFailed("Invalid Dixon–Coles correction")
    return factor, delta_home, delta_away


def _design(rows: Sequence[ResearchMatch], clubs: tuple[str, ...]):
    index = {club: i for i, club in enumerate(clubs)}
    count = len(clubs)
    n = len(rows)
    home = np.array([index[row.home_id] for row in rows])
    away = np.array([index[row.away_id] for row in rows])
    matrix = np.zeros((2 * n, 2 + 2 * count))
    matrix[:, 0] = 1
    matrix[:n, 1] = 1
    idx = np.arange(n)
    matrix[idx, home + 2] = 1
    matrix[idx, away + 2 + count] = 1
    matrix[idx + n, away + 2] = 1
    matrix[idx + n, home + 2 + count] = 1
    return matrix


def _weights(ages, half_life):
    weights = np.ones(len(ages)) if half_life is None else np.exp2(-ages / half_life)
    return weights / np.mean(weights)


def _center(parameters, count: int):
    values = np.array(parameters, dtype=float, copy=True)
    effects = values[2:].reshape(2, count)
    effects -= effects.mean(axis=1, keepdims=True)
    return values


def _objective(parameters, matrix, hg, ag, weights, config: GoalConfig):
    count = (len(parameters) - 2) // 2
    coefficients = _center(parameters, count)
    n = len(hg)
    rates, derivatives = _rates(matrix @ coefficients)
    home, away = rates[:n], rates[n:]
    correction, dh, da = _correction(home, away, hg, ag, config.rho)
    # Score factorials are constant for a given training cohort.
    loss = weights @ (
        home + away - hg * np.log(home) - ag * np.log(away) - np.log(correction)
    )
    log_rate_gradient = np.concatenate(
        (
            weights * (home - hg - dh / correction),
            weights * (away - ag - da / correction),
        )
    )
    gradient = matrix.T @ (log_rate_gradient * derivatives)
    effects = coefficients[2:]
    loss += (config.penalty / 2) * (effects @ effects)
    gradient[2:] += config.penalty * effects
    gradient = _center(gradient, count)
    if not np.isfinite(loss) or not np.all(np.isfinite(gradient)):
        raise FitFailed("Nonfinite likelihood or gradient")
    return float(loss), gradient


def fit_goal_model(
    rows: Sequence[ResearchMatch],
    cutoff: date,
    config: GoalConfig,
    check_deadline: Callable[[], None],
    initial: GoalFit | None = None,
) -> GoalFit:
    """Fit once. The caller owns retry, cache and study-wide limits."""
    clubs = tuple(sorted({club for row in rows for club in (row.home_id, row.away_id)}))
    if not rows or any(row.archive_date > cutoff for row in rows):
        raise FitFailed("Invalid fitted training cohort")
    matrix = _design(rows, clubs)
    hg = np.array([row.home_goals for row in rows])
    ag = np.array([row.away_goals for row in rows])
    weights = _weights(
        np.array([(cutoff - row.archive_date).days for row in rows]), config.half_life
    )
    count = len(clubs)
    start = np.zeros(2 + 2 * count)
    if initial is not None:
        previous = {club: i for i, club in enumerate(initial.clubs)}
        start[:2] = initial.coefficients[:2]
        for i, club in enumerate(clubs):
            if club in previous:
                old = previous[club]
                start[2 + i] = initial.coefficients[2 + old]
                start[2 + count + i] = initial.coefficients[2 + len(previous) + old]
    calls = 0

    def objective(parameters):
        nonlocal calls
        check_deadline()
        if calls >= MAX_EVALUATIONS:
            raise FitFailed("Objective evaluation limit reached")
        calls += 1
        return _objective(parameters, matrix, hg, ag, weights, config)

    result = minimize(
        objective,
        start,
        jac=True,
        method="L-BFGS-B",
        options={
            "maxiter": MAX_ITERATIONS,
            "maxfun": MAX_EVALUATIONS,
            "ftol": 1e-10,
            "gtol": 1e-6,
        },
    )
    check_deadline()
    if (
        not result.success
        or not np.isfinite(result.fun)
        or not np.all(np.isfinite(result.x))
    ):
        raise FitFailed(f"Optimizer did not converge (status {result.status})")
    coefficients = _center(result.x, count)
    return GoalFit(clubs, tuple(map(float, coefficients)))


def goal_rates(fit: GoalFit, home: str, away: str) -> tuple[float, float]:
    values = fit.coefficients
    index = {club: i for i, club in enumerate(fit.clubs)}
    count = len(index)

    def effect(club: str, offset: int) -> float:
        return values[offset + index[club]] if club in index else 0.0

    home_rate, away_rate = _rates(
        np.array(
            [
                values[0] + values[1] + effect(home, 2) + effect(away, 2 + count),
                values[0] + effect(away, 2) + effect(home, 2 + count),
            ]
        )
    )[0]
    return float(home_rate), float(away_rate)


def outcome_probabilities(home: float, away: float, rho: float) -> Probabilities:
    if rho not in RHO_VALUES or not (
        MIN_RATE <= home <= MAX_RATE and MIN_RATE <= away <= MAX_RATE
    ):
        raise FitFailed("Invalid scoring rates or Dixon–Coles correlation")
    base = scoreline_distribution(home, away)
    if rho == 0:
        return base.home_win, base.draw, base.away_win
    grid = base.scorelines
    cells = ((0, 0), (0, 1), (1, 0), (1, 1))
    factors, _, _ = _correction(
        home, away, np.array([0, 0, 1, 1]), np.array([0, 1, 0, 1]), rho
    )
    changes = [
        grid[h][a] * (float(factor) - 1)
        for (h, a), factor in zip(cells, factors, strict=True)
    ]
    mass = fsum(changes)
    if abs(mass) > 1e-12:
        raise FitFailed("Dixon–Coles correction changes total grid mass")
    total = 1 + mass
    probabilities = (
        (base.home_win + changes[2]) / total,
        (base.draw + changes[0] + changes[3]) / total,
        (base.away_win + changes[1]) / total,
    )
    if (
        not all(0 <= p <= 1 for p in probabilities)
        or abs(fsum(probabilities) - 1) > 1e-12
    ):
        raise FitFailed("Invalid Dixon–Coles outcome probabilities")
    return probabilities
