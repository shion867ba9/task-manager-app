from datetime import date, datetime

import pytest


def test_effort_breakdown_clips_to_period(ctx) -> None:
    other = ctx.Project(name="P2")
    ctx.db.session.add(other)
    ctx.db.session.commit()
    ctx.db.session.add_all(
        [
            ctx.Task(title="跨ぎ", project_id=other.id, status="MTG",
                     scheduled_start=datetime(2026, 12, 1, 22), scheduled_end=datetime(2026, 12, 2, 2)),
            ctx.Task(title="期間外", project_id=other.id,
                     scheduled_start=datetime(2026, 12, 5, 10), scheduled_end=datetime(2026, 12, 5, 12)),
            ctx.Task(title="未割り当て", scheduled_start=datetime(2026, 12, 1, 15), scheduled_end=datetime(2026, 12, 1, 15, 30)),
            ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 1, 10), end_at=datetime(2026, 12, 1, 10, 45)),
        ]
    )
    ctx.db.session.commit()

    data = ctx.effort_breakdown(date(2026, 12, 1), date(2026, 12, 1))
    rows = {r["name"]: r for r in data["projects"]}
    assert rows["P1"]["planned"] == 3.0 and rows["P1"]["tasks"] == 3
    assert rows["P1"]["actual"] == 0.75 and rows["P1"]["with_worklog"] == 1
    assert rows["P1"]["themes"][0]["name"] == "T1"
    assert rows["P2"]["planned"] == 2.0 and rows["P2"]["tasks"] == 1
    assert rows["(プロジェクト未割り当て)"]["planned"] == 0.5
    assert data["total"]["planned"] == 5.5
    assert [r["name"] for r in data["projects"]] == ["P1", "P2", "(プロジェクト未割り当て)"]
    assert {r["name"]: r["planned"] for r in data["statuses"]} == {"未着手": 3.5, "MTG": 2.0}
    assert sum(r["planned"] for r in data["statuses"]) == pytest.approx(data["total"]["planned"])


def test_dashboard_pages(ctx) -> None:
    c = ctx.app.test_client()
    html = c.get("/dashboard?from=2026-12-01&to=2026-12-07").get_data(as_text=True)
    assert "P1" in html and "T1" in html and "3.0" in html
    assert "予定はありません" in c.get("/dashboard?from=2020-01-01&to=2020-01-02").get_data(as_text=True)
    assert c.get("/dashboard?from=bad").status_code == 200
    assert c.get("/api/effort?from=2026-12-07&to=2026-12-01").get_json()["total"]["planned"] == 3.0


def test_tiny_overlap_does_not_break_page(ctx) -> None:
    ctx.Task.query.delete()
    ctx.db.session.add(ctx.Task(title="日またぎ", scheduled_start=datetime(2026, 12, 1, 23, 59, 50), scheduled_end=datetime(2026, 12, 2, 1)))
    ctx.db.session.commit()
    data = ctx.effort_breakdown(date(2026, 12, 1), date(2026, 12, 1))
    assert data["total"]["planned"] == 0.0 and data["total"]["tasks"] == 1
    r = ctx.app.test_client().get("/dashboard?from=2026-12-01&to=2026-12-01")
    assert r.status_code == 200 and "日またぎ" not in r.get_data(as_text=True) and "0%" in r.get_data(as_text=True)
