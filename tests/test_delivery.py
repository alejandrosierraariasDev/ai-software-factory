from __future__ import annotations

from datetime import UTC, datetime, timedelta

from factory.demo import run_demo
from factory.quality.delivery import deadline_risk, report

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


def test_deadline_rules() -> None:
    assert (
        deadline_risk(now=NOW, due=NOW - timedelta(hours=1), slices_left=1, hours_per_slice=2).action
        == "late"
    )
    assert (
        deadline_risk(now=NOW, due=NOW + timedelta(hours=3), slices_left=2, hours_per_slice=2).action
        == "at_risk"
    )
    assert (
        deadline_risk(now=NOW, due=NOW + timedelta(hours=5), slices_left=2, hours_per_slice=2).action == "ok"
    )
    assert deadline_risk(
        now=NOW, due=NOW + timedelta(hours=5), slices_left=2, hours_per_slice=None
    ).rule_id == ("DELIVERY-3")


def test_report_from_real_events() -> None:
    from factory.control_plane.registry import Registry

    reg = Registry()
    reg.log_event("X-1", "agent_call", {"role": "developer"})
    reg.log_event("X-1", "remediation", {"role": "orchestrator"})
    reg.log_event("X-1", "agent_call", {"role": "developer"})
    reg.log_event("X-1", "merged", {"role": "orchestrator"})
    r = report(
        "X-1",
        reg.events("X-1"),
        pipeline_metrics={"vulnerabilities_high_critical": 0},
        tests_total=12,
        due=NOW + timedelta(days=1),
        now=NOW,
        slices_left=0,
    )
    assert r.status == "merged" and r.developer_attempts == 2 and r.remediation_cycles == 1
    assert r.lead_time_hours is not None and r.deadline_risk == "ok" and r.tests_total == 12


def test_demo_still_merges() -> None:
    status, table = run_demo()
    assert status == "merged" and "GIT-5" in table
