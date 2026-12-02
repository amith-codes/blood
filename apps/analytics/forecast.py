"""Synthetic demand history and a lightweight 14-day shortage forecast.

Model (per blood group × component series):
    forecast(t) = level_t + trend_t * h               (Holt double exponential smoothing)
                  × weekly_index[weekday]               (multiplicative weekly seasonality)
                  × annual_ratio                        (same window last year vs. the window before it)

The annual ratio is what captures the monsoon / dengue platelet ramp-up
without needing a heavy model: if last year demand rose 60% between
"the 2 weeks before today's date" and "the 2 weeks after", we expect the
same shape this year.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

GROUPS = ["O+", "B+", "A+", "AB+", "O-", "B-", "A-", "AB-"]
GROUP_SHARE = {"O+": 0.33, "B+": 0.30, "A+": 0.21, "AB+": 0.07, "O-": 0.035, "B-": 0.025, "A-": 0.02, "AB-": 0.01}
COMPONENT_BASE = {"RED_CELLS": 60.0, "PLATELETS": 22.0, "PLASMA": 12.0, "WHOLE_BLOOD": 8.0}
WEEKDAY_FACTOR = [1.08, 1.06, 1.05, 1.04, 1.03, 0.86, 0.80]  # Mon..Sun (elective surgery dips on weekends)


def dengue_factor(d: date) -> float:
    """Platelet demand multiplier: smooth bump peaking mid-September (Bengaluru dengue season)."""
    peak = date(d.year, 9, 15)
    days = (d - peak).days
    return 1.0 + 1.6 * math.exp(-(days / 32.0) ** 2)


def monsoon_factor(d: date) -> float:
    """Mild all-component lift in the monsoon (road accidents, infections)."""
    peak = date(d.year, 8, 1)
    days = (d - peak).days
    return 1.0 + 0.15 * math.exp(-(days / 45.0) ** 2)


def generate_demand_history(end: date, days: int = 730, seed: int = 42) -> list:
    """Return unsaved HistoricalDemand rows for ``days`` days ending yesterday."""
    from apps.analytics.models import HistoricalDemand

    rng = random.Random(seed)
    rows = []
    for i in range(days, 0, -1):
        d = end - timedelta(days=i)
        growth = 1.0 + 0.06 * (days - i) / 365  # ~6%/yr growth
        for comp, base in COMPONENT_BASE.items():
            season = monsoon_factor(d) * (dengue_factor(d) if comp == "PLATELETS" else 1.0)
            for g in GROUPS:
                mu = base * GROUP_SHARE[g] * WEEKDAY_FACTOR[d.weekday()] * season * growth
                # Poisson-ish noise via a gaussian approximation (fast and reproducible).
                val = max(0, int(round(rng.gauss(mu, math.sqrt(mu) + 0.3))))
                rows.append(HistoricalDemand(date=d, blood_group=g, component=comp, units=val))
    return rows


@dataclass
class SeriesForecast:
    blood_group: str
    component: str
    history: list[tuple[date, int]]
    forecast: list[tuple[date, float]]

    @property
    def total_next_14(self) -> float:
        return sum(v for _, v in self.forecast)

    @property
    def total_last_14(self) -> float:
        return float(sum(v for _, v in self.history[-14:]))

    @property
    def change_pct(self) -> float:
        last = self.total_last_14
        return 0.0 if last == 0 else (self.total_next_14 - last) / last * 100


def holt_forecast(values: list[float], horizon: int, alpha: float = 0.12, beta: float = 0.03, phi: float = 0.9) -> list[float]:
    """Holt's damped-trend smoothing on deseasonalised values (robust to day-to-day noise)."""
    if not values:
        return [0.0] * horizon
    level, trend = sum(values[:7]) / min(len(values), 7), 0.0
    for v in values[1:]:
        prev_level = level
        level = alpha * v + (1 - alpha) * (level + phi * trend)
        trend = beta * (level - prev_level) + (1 - beta) * phi * trend
    out, damp = [], 0.0
    for h in range(horizon):
        damp += phi ** (h + 1)
        out.append(max(level + damp * trend, 0.0))
    return out


def forecast_series(series: dict[date, int], today: date, horizon: int = 14) -> list[tuple[date, float]]:
    """Forecast one daily series with weekly seasonality and a year-over-year seasonal ratio."""
    days = sorted(series)
    recent = [d for d in days if d >= today - timedelta(days=120)]
    if len(recent) < 21:
        return [(today + timedelta(days=h), 0.0) for h in range(horizon)]

    # Weekly indices from the recent window.
    by_wd: dict[int, list[int]] = defaultdict(list)
    for d in recent:
        by_wd[d.weekday()].append(series[d])
    overall = sum(series[d] for d in recent) / len(recent) or 1.0
    weekly = {wd: (sum(v) / len(v)) / overall if v else 1.0 for wd, v in by_wd.items()}

    deseason = [series[d] / max(weekly[d.weekday()], 1e-6) for d in recent]
    # The smoothed level reflects recent weeks; the year-over-year ratio below adds the upcoming seasonal shape.
    base = holt_forecast(deseason[-56:], horizon)

    # Year-over-year ratio: next 14 days last year vs. previous 14 days last year.
    ly = today - timedelta(days=364)
    before = [series.get(ly - timedelta(days=k)) for k in range(1, 15)]
    after = [series.get(ly + timedelta(days=k)) for k in range(0, 14)]
    ratio = 1.0
    if all(v is not None for v in before + after) and sum(before) > 0:
        ratio = min(max(sum(after) / sum(before), 0.5), 2.5)

    out = []
    for h in range(horizon):
        d = today + timedelta(days=h)
        # Ramp the seasonal ratio in across the horizon rather than applying it as a step.
        r = 1.0 + (ratio - 1.0) * (h + 1) / horizon
        out.append((d, round(base[h] * weekly[d.weekday()] * max(r, 0.4), 2)))
    return out


def build_forecasts(component: str | None = None, today: date | None = None, horizon: int = 14) -> list[SeriesForecast]:
    """Forecast every blood group (optionally one component) from HistoricalDemand rows."""
    from django.utils import timezone

    from apps.analytics.models import HistoricalDemand

    today = today or timezone.localdate()
    qs = HistoricalDemand.objects.filter(date__gte=today - timedelta(days=400), date__lt=today)
    if component:
        qs = qs.filter(component=component)
    series: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for row in qs.values_list("blood_group", "date", "units"):
        series[row[0]][row[1]] += row[2]

    results = []
    for g in GROUPS:
        s = dict(series.get(g, {}))
        hist = [(d, s[d]) for d in sorted(s) if d >= today - timedelta(days=42)]
        results.append(SeriesForecast(g, component or "ALL", hist, forecast_series(s, today, horizon)))
    return results
