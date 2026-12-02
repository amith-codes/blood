"""Train the show-up prediction model and print its evaluation.

Real outcomes recorded in the app (accepted/donated vs. declined/no response)
are appended to the synthetic history, so the model improves as the
screening loop feeds back data.
"""
from __future__ import annotations

import numpy as np
from django.core.management.base import BaseCommand

from apps.matching.features import FEATURES, to_row
from apps.matching.model import train
from apps.matching.models import DonorMatch


def real_outcomes() -> tuple[np.ndarray, np.ndarray]:
    S = DonorMatch.Status
    positive = {S.ACCEPTED, S.EN_ROUTE, S.ARRIVED, S.DONATED, S.DEFERRED_AT_SCREENING}
    negative = {S.DECLINED, S.NO_RESPONSE}
    rows, labels = [], []
    for features, status in DonorMatch.objects.filter(status__in=positive | negative).values_list("features", "status"):
        if features and all(k in features for k in FEATURES):
            rows.append(to_row(features))
            labels.append(1 if status in positive else 0)
    return np.array(rows, dtype=float).reshape(-1, len(FEATURES)), np.array(labels, dtype=int)


class Command(BaseCommand):
    help = "Train the GradientBoosting show-up model; prints ROC-AUC and feature importances."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--samples", type=int, default=30000)

    def handle(self, *args, seed: int, samples: int, **opts) -> None:
        extra = real_outcomes()
        self.stdout.write(f"Training on {samples:,} synthetic records + {len(extra[0])} real outcomes...")
        m = train(seed=seed, n=samples, extra=extra)
        self.stdout.write(self.style.SUCCESS(f"ROC-AUC: {m['roc_auc']:.3f}   Brier: {m['brier']:.3f}   base rate: {m['base_rate']:.1%}"))
        self.stdout.write("Feature importances:")
        for fi in m["feature_importances"]:
            bar = "#" * int(fi["importance"] * 60)
            self.stdout.write(f"  {fi['feature']:<32} {fi['importance']:.3f} {bar}")
