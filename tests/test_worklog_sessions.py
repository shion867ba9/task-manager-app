from datetime import datetime


def test_session_records_open_time_and_fills_start(ctx) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1))
    ctx.db.session.commit()
    c = ctx.app.test_client()

    opened = c.post("/api/worklog/1/session/open").get_json()
    log = ctx.db.session.get(ctx.TaskWorkLog, 1)
    assert log.start_at is not None

    session = ctx.db.session.get(ctx.WorkSession, opened["session_id"])
    session.opened_at = datetime(2026, 12, 1, 10, 0)
    session.last_seen_at = datetime(2026, 12, 1, 10, 20)
    ctx.db.session.commit()
    assert ctx.session_seconds(1) == 20 * 60

    assert c.post(f"/api/session/{session.id}/close").status_code == 200
    ctx.db.session.expire_all()
    closed_at = ctx.db.session.get(ctx.WorkSession, session.id).closed_at
    assert closed_at is not None
    c.post(f"/api/session/{session.id}/beat")
    ctx.db.session.expire_all()
    assert ctx.db.session.get(ctx.WorkSession, session.id).closed_at == closed_at


def test_session_keeps_existing_start(ctx) -> None:
    start = datetime(2026, 12, 1, 10)
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=start))
    ctx.db.session.commit()
    ctx.app.test_client().post("/api/worklog/1/session/open")
    ctx.db.session.expire_all()
    assert ctx.db.session.get(ctx.TaskWorkLog, 1).start_at == start


def test_delete_worklog_removes_sessions(ctx) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1))
    ctx.db.session.commit()
    c = ctx.app.test_client()
    c.post("/api/worklog/1/session/open")
    assert c.post("/worklog/delete/1").status_code == 302
    assert ctx.WorkSession.query.count() == 0
