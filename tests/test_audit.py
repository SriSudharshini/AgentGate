import json
import sqlite3

import pytest

from agentgate.audit import AuditLog


@pytest.fixture
def log(tmp_path):
    log = AuditLog(sqlite3.connect(tmp_path / "log.sqlite"), tmp_path / "head.json")
    for n in range(5):
        log.append("s1", {"tool": "send_email", "n": n})
    return log


def test_untouched_log_verifies(log):
    assert log.verify().ok
    assert log.verify().rows == 5


def test_editing_a_row_is_found(log):
    log.db.execute("UPDATE audit SET record=? WHERE seq=3", (json.dumps({"tool": "nothing"}),))
    status = log.verify()
    assert not status.ok and status.broken_at == 3


def test_deleting_a_middle_row_is_found(log):
    log.db.execute("DELETE FROM audit WHERE seq=2")
    assert not log.verify().ok


def test_cutting_off_the_end_is_found_by_the_separate_head(log):
    log.db.execute("DELETE FROM audit WHERE seq=5")
    assert "saved head" in log.verify().problem
