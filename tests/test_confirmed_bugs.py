from datetime import datetime


def test_delete_task(ctx) -> None:
    c = ctx.app.test_client()
    r = c.post("/api/task/delete/1")
    assert r.status_code == 200
    assert ctx.db.session.get(ctx.Task, 1) is None


def test_merge_tasks_moves_worklogs(ctx) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=2, start_at=datetime(2026, 12, 1, 11)))
    ctx.db.session.commit()
    c = ctx.app.test_client()
    r = c.post("/tasks/merge", data={"task_ids": "2,3", "title": "merged"})
    assert r.status_code == 200
    merged = ctx.Task.query.filter_by(title="merged").one()
    assert [w.task_id for w in ctx.TaskWorkLog.query.all()] == [merged.id]


def test_worklog_form_save(ctx) -> None:
    c = ctx.app.test_client()
    assert c.get("/worklog/new?task_id=1").status_code == 200
    log = ctx.TaskWorkLog.query.one()
    r = c.post(
        "/worklog/new",
        data={"log_id": log.id, "task_id": 1, "start_at": "2026-12-01T10:00", "end_at": "", "status": "実績", "memo": "x"},
    )
    assert r.status_code == 302
    ctx.db.session.expire_all()
    log = ctx.TaskWorkLog.query.one()
    assert log.start_at == datetime(2026, 12, 1, 10) and log.end_at is None and log.task_id == 1


def test_existing_worklog_is_reused(ctx) -> None:
    c = ctx.app.test_client()
    c.get("/worklog/new?task_id=1")
    r = c.get("/worklog/new?task_id=1")
    assert r.status_code == 302 and "/worklog/page/" in r.headers["Location"]
    assert ctx.TaskWorkLog.query.count() == 1


def test_update_keeps_created_at(ctx) -> None:
    c = ctx.app.test_client()
    before = ctx.db.session.get(ctx.Task, 1).created_at
    r = c.post("/task/update/1", data={"scheduled_start": "2026-12-02T10:00", "scheduled_end": "2026-12-02T11:00"})
    assert r.status_code == 200
    ctx.db.session.expire_all()
    task = ctx.db.session.get(ctx.Task, 1)
    assert task.created_at == before and task.scheduled_start.day == 2


def test_api_tasks_is_completed(ctx) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1))
    ctx.db.session.commit()
    events = {e["id"]: e for e in ctx.app.test_client().get("/api/tasks").get_json()}
    assert events[1]["is_completed"] is True and events[1]["worklog_id"] is not None
    assert events[2]["is_completed"] is False and events[2]["worklog_id"] is None


def test_fix_project_colors(ctx) -> None:
    ctx.db.session.add(ctx.Project(name="nocolor"))
    ctx.db.session.commit()
    assert ctx.app.test_client().get("/admin/fix_project_colors").status_code == 200
    assert ctx.Project.query.filter_by(name="nocolor").one().color


def test_split_keeps_worklogs(ctx) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 1, 10, 5)))
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 1, 10, 40)))
    ctx.db.session.commit()
    r = ctx.app.test_client().post("/task/split/1", data={"split_time": "2026-12-01T10:30"})
    assert r.status_code == 200
    first = ctx.Task.query.filter(ctx.Task.title.like("%前半%")).one()
    second = ctx.Task.query.filter(ctx.Task.title.like("%後半%")).one()
    logs = ctx.TaskWorkLog.query.order_by(ctx.TaskWorkLog.start_at).all()
    assert [w.task_id for w in logs] == [first.id, second.id]
