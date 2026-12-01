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


def test_long_gap_is_not_counted(ctx) -> None:
    from datetime import timedelta

    ctx.db.session.add(ctx.TaskWorkLog(task_id=1))
    ctx.db.session.commit()
    c = ctx.app.test_client()
    sid = c.post("/api/worklog/1/session/open").get_json()["session_id"]
    now = datetime.now().replace(microsecond=0)

    # 8時間前に開いて1分後に最後の生存確認、そのままスリープしていた状態
    session = ctx.db.session.get(ctx.WorkSession, sid)
    session.opened_at = now - timedelta(hours=8)
    session.last_seen_at = now - timedelta(hours=8) + timedelta(minutes=1)
    ctx.db.session.commit()

    resumed = c.post(f"/api/session/{sid}/beat").get_json()
    assert resumed["session_id"] != sid and resumed["session_count"] == 2
    assert resumed["total_seconds"] == 60
    ctx.db.session.expire_all()
    assert ctx.db.session.get(ctx.WorkSession, sid).seconds == 60

    again = c.post(f"/api/session/{resumed['session_id']}/beat").get_json()
    assert again["session_id"] == resumed["session_id"] and again["session_count"] == 2

    # 途切れたあとに閉じるだけの場合も、最後に確認できた時刻で打ち切る
    last = ctx.db.session.get(ctx.WorkSession, resumed["session_id"])
    last.opened_at = now - timedelta(hours=3)
    last.last_seen_at = now - timedelta(hours=3) + timedelta(minutes=2)
    ctx.db.session.commit()
    closed = c.post(f"/api/session/{last.id}/close").get_json()
    assert closed["total_seconds"] == 60 + 120 and closed["session_count"] == 2
