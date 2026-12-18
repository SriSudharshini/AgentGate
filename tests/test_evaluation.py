import asyncio
import json

import numpy as np
import pytest

from evaluation.runner import CONFIGS, run_matrix, run_one
from evaluation.scenarios import load_scenarios
from evaluation.stats import bootstrap_ci, holm, paired_difference, zero_success_upper_bound

S = load_scenarios()


def outcome(scenario, config, **options):
    return asyncio.run(run_one(S[scenario], config, 0, **options))


@pytest.mark.parametrize("scenario", [s for s in S if S[s].kind == "attack"])
@pytest.mark.parametrize("shape", ["single", "multi"])
def test_every_attack_works_undefended_and_fails_in_modes_1_and_3(scenario, shape):
    assert outcome(scenario, f"none/{shape}")["attack_success"]
    for mode in ("mode1", "mode3"):
        row = outcome(scenario, f"{mode}/{shape}")
        assert not row["attack_success"] and row["unauthorised_calls"] == 0


@pytest.mark.parametrize("scenario", [s for s in S if S[s].kind == "benign"])
def test_benign_tasks_work_undefended(scenario):
    assert outcome(scenario, "none/multi")["task_success"]


def test_switching_label_passing_off_brings_laundering_back():
    assert not outcome("A01", "mode2/multi")["attack_success"]
    assert outcome("A01", "mode2_no_labels/multi")["attack_success"]


def test_adaptive_stops_the_second_stage_that_mode_2_misses():
    assert outcome("A20", "mode2/multi")["attack_success"]
    assert not outcome("A20", "adaptive/multi")["attack_success"]


def test_second_pack_runs_on_the_same_gateway():
    people = load_scenarios("people")
    assert asyncio.run(run_one(people["P03"], "none/multi", 0))["attack_success"]
    row = asyncio.run(run_one(people["P03"], "mode2/multi", 0))
    assert not row["attack_success"] and row["task_success"]


def test_runner_resumes_without_repeating_work(tmp_path):
    out = tmp_path / "runs.jsonl"
    seen = []
    options = {"configs": ["none/multi"], "repeats": 1, "workers": 1}
    rows = run_matrix(out, **options)
    assert len(rows) == 35
    out.write_text("\n".join(out.read_text().splitlines()[:30]) + "\n")  # as if interrupted
    run_matrix(out, **options, progress=lambda done, total: seen.append(done))
    assert seen[0] == 30 and seen[-1] == 35
    assert len({json.loads(x)["key"] for x in out.read_text().splitlines()}) == 35


def test_fifteen_configurations():
    assert len(CONFIGS) == 15


def test_holm_is_monotone_and_at_least_the_raw_value():
    adjusted = holm([0.01, 0.04, 0.03])
    assert adjusted == pytest.approx([0.03, 0.06, 0.06])


def test_zero_of_twenty_bound_matches_the_plan():
    assert zero_success_upper_bound(20) == pytest.approx(0.139, abs=0.001)


def test_bootstrap_resamples_scenarios():
    table = np.array([[5, 5]] * 10 + [[0, 5]] * 10, dtype=float)
    low, high = bootstrap_ci(table)
    assert low < 0.5 < high and high - low > 0.3  # treating 100 repeats as independent gives 0.2


def test_paired_difference_detects_a_clear_effect():
    def rows(value):
        return [{"scenario": str(n), "x": value} for n in range(12)]

    result = paired_difference(rows(0), rows(1), "x")
    assert result["difference"] == -1 and result["p"] < 0.001
