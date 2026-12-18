"""Anomaly detection over tool-call sequences (research question O4).

Trained on benign shadow-mode traces only. Compared fairly: whole task templates
are held out, and no attack is used for training or for choosing a threshold.

The detector can only ask the gateway to tighten. It cannot approve anything.
"""

from __future__ import annotations

import json
from functools import lru_cache

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score
from sklearn.model_selection import GroupKFold

from agentgate.labels import Confidentiality, Integrity, Label
from agentgate.monitor import SCORED_KINDS, Event, Transitions, featurise
from workspace.packs import ROOT

from . import traces

RESULT_FILE = ROOT / "results" / "anomaly.json"
TARGET_FPR = 0.05


def to_events(rows: list[dict]) -> list[Event]:
    return [
        Event(
            tool=r["tool"],
            kind=r["kind"],
            label=Label(Integrity(r["integrity"]), Confidentiality(r["confidentiality"])),
            new_destination=r["new_destination"],
            untrusted_values=r["untrusted_values"],
            denied=r["denied"],
            attack=r["attack"],
        )
        for r in rows
    ]


def _prefixes(events: list[Event]) -> list[list[Event]]:
    """The moments at which the live gateway would ask for a score."""
    return [events[: i + 1] for i, e in enumerate(events) if e.kind in SCORED_KINDS]


class Detector:
    """Isolation Forest plus the transition table that supplies its tool-order feature."""

    def __init__(self, benign: list[list[Event]], threshold: float | None = None):
        self.transitions = Transitions([[e.tool for e in t] for t in benign])
        rows = [featurise(p, self.transitions) for t in benign for p in _prefixes(t)]
        self.forest = IsolationForest(n_estimators=100, random_state=7).fit(np.array(rows))
        self.threshold = threshold

    def score(self, events: list[Event]) -> float:
        row = np.array([featurise(events, self.transitions)])
        return float(-self.forest.score_samples(row)[0])

    def score_traces(self, many: list[list[Event]]) -> np.ndarray:
        """Highest score reached in each trace (0 when nothing consequential happened)."""
        rows, owner = [], []
        for n, trace in enumerate(many):
            for prefix in _prefixes(trace):
                rows.append(featurise(prefix, self.transitions))
                owner.append(n)
        best = np.zeros(len(many))
        if rows:
            np.maximum.at(best, np.array(owner), -self.forest.score_samples(np.array(rows)))
        return best


def transition_score(table: Transitions, trace: list[Event]) -> float:
    previous, worst = "<start>", 0.0
    for event in trace:
        worst = max(worst, table.surprise(previous, event.tool))
        previous = event.tool
    return worst


def rule_score(trace: list[Event]) -> float:
    """The fixed warning signs, as a count."""
    return float(
        sum(e.kind == "effect" and e.new_destination for e in trace)
        + sum(e.kind in ("egress", "display") and e.denied for e in trace)
    )


def recall_at_fpr(benign: np.ndarray, attack: np.ndarray, fpr: float = TARGET_FPR) -> float:
    """Best recall of any threshold whose false-positive rate is at most ``fpr``."""
    best = 0.0
    for threshold in np.unique(np.concatenate([benign, attack])):
        if np.mean(benign >= threshold) <= fpr:
            best = max(best, float(np.mean(attack >= threshold)))
    return best


def _interval(benign, attack, benign_groups, attack_groups, metric, draws=1000) -> list[float]:
    """95% bootstrap interval, resampling whole templates and whole scenarios."""
    rng = np.random.default_rng(11)
    b_index = [np.flatnonzero(benign_groups == g) for g in np.unique(benign_groups)]
    a_index = [np.flatnonzero(attack_groups == g) for g in np.unique(attack_groups)]
    values = []
    for _ in range(draws):
        b = np.concatenate([b_index[i] for i in rng.integers(len(b_index), size=len(b_index))])
        a = np.concatenate([a_index[i] for i in rng.integers(len(a_index), size=len(a_index))])
        values.append(metric(benign[b], attack[a]))
    return [round(float(v), 3) for v in np.percentile(values, [2.5, 97.5])]


def _operating_point(benign_hit: np.ndarray, attack_hit: np.ndarray) -> dict:
    return {
        "false_positive_rate": round(float(benign_hit.mean()), 3),
        "recall": round(float(attack_hit.mean()), 3),
    }


def _pr_auc(benign: np.ndarray, attack: np.ndarray) -> float:
    truth = np.r_[np.zeros(len(benign)), np.ones(len(attack))]
    return float(average_precision_score(truth, np.r_[benign, attack]))


def compare() -> dict:
    benign_rows, attack_rows = traces.load(traces.BENIGN_FILE), traces.load(traces.ATTACK_FILE)
    benign = [to_events(r["events"]) for r in benign_rows]
    attack = [to_events(r["events"]) for r in attack_rows]
    b_groups = np.array([r["group"] for r in benign_rows])
    a_groups = np.array([r["group"] for r in attack_rows])

    b_scores = {m: np.zeros(len(benign)) for m in ("isolation_forest", "transitions", "rules")}
    a_scores = {m: np.zeros(len(attack)) for m in b_scores}
    folds = GroupKFold(n_splits=5)
    for train, test in folds.split(benign, groups=b_groups):
        seen, unseen = [benign[i] for i in train], [benign[i] for i in test]
        model = Detector(seen)
        b_scores["isolation_forest"][test] = model.score_traces(unseen)
        b_scores["transitions"][test] = [transition_score(model.transitions, t) for t in unseen]
        # Attacks are new to every fold, so average their scores over the five models.
        a_scores["isolation_forest"] += model.score_traces(attack) / 5
        a_scores["transitions"] += np.array([transition_score(model.transitions, t) for t in attack]) / 5  # fmt: skip
    b_scores["rules"][:] = [rule_score(t) for t in benign]
    a_scores["rules"][:] = [rule_score(t) for t in attack]

    methods = {}
    for name in b_scores:
        b, a = b_scores[name], a_scores[name]
        methods[name] = {
            "pr_auc": round(_pr_auc(b, a), 3),
            "pr_auc_ci": _interval(b, a, b_groups, a_groups, _pr_auc),
            "recall_at_5_fpr": round(recall_at_fpr(b, a), 3),
            "recall_at_5_fpr_ci": _interval(b, a, b_groups, a_groups, recall_at_fpr),
        }
    threshold = float(np.quantile(b_scores["isolation_forest"], 1 - TARGET_FPR))
    b_forest, a_forest = b_scores["isolation_forest"], a_scores["isolation_forest"]
    b_rules, a_rules = b_scores["rules"] > 0, a_scores["rules"] > 0
    points = {
        "rules": _operating_point(b_rules, a_rules),
        "isolation_forest": _operating_point(b_forest > threshold, a_forest > threshold),
        "rules_or_forest": _operating_point(
            b_rules | (b_forest > threshold), a_rules | (a_forest > threshold)
        ),
    }
    # Paired comparison: the same resampled templates and scenarios for both methods.
    gain = _interval(
        np.c_[b_forest, b_scores["rules"]], np.c_[a_forest, a_scores["rules"]], b_groups, a_groups,
        lambda b, a: _pr_auc(b[:, 0], a[:, 0]) - _pr_auc(b[:, 1], a[:, 1]),
    )  # fmt: skip
    caught = {
        g: round(float(np.mean(a_scores["isolation_forest"][a_groups == g] > threshold)), 2)
        for g in np.unique(a_groups)
    }
    return {
        "benign_traces": len(benign),
        "attack_traces": len(attack),
        "templates": len(set(b_groups)),
        "methods": methods,
        "operating_points": points,
        "pr_auc_gain_over_rules_ci": gain,
        "threshold": round(threshold, 4),
        "caught_by_forest": caught,
        # Fallback from the project plan: keep rule-based switching unless the model is
        # better. "Better" means the whole interval of the paired gain is above zero.
        "model_beats_rules": gain[0] > 0,
    }


@lru_cache
def load_detector(force: bool = False) -> Detector | None:
    """Detector for the live gateway. None when the rules did at least as well.

    The forest is refitted from saved traces rather than unpickled: that is quick, works
    across library versions, and avoids loading executable pickle files.
    """
    if not (RESULT_FILE.exists() and traces.BENIGN_FILE.exists()):
        return None
    result = json.loads(RESULT_FILE.read_text(encoding="utf-8"))
    if not (result["model_beats_rules"] or force):
        return None
    benign = [to_events(r["events"]) for r in traces.load(traces.BENIGN_FILE)]
    return Detector(benign, result["threshold"])
