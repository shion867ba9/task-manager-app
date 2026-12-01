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


def test_opening_worklog_form_creates_nothing(ctx) -> None:
    c = ctx.app.test_client()
    assert c.get("/worklog/new?task_id=1&start_at=2026-12-01T10:00").status_code == 200
    assert c.get("/worklog/new?start_at=2026-12-01T09:00").status_code == 200
    assert ctx.TaskWorkLog.query.count() == 0


def test_worklog_form_save_then_reuse(ctx) -> None:
    c = ctx.app.test_client()
    r = c.post(
        "/worklog/new",
        data={"log_id": "", "task_id": "1", "start_at": "2026-12-01T10:00", "end_at": "", "status": "MTG", "memo": "x"},
    )
    log = ctx.TaskWorkLog.query.one()
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/worklog/page/{log.id}")
    assert log.start_at == datetime(2026, 12, 1, 10) and log.end_at is None
    assert (log.task_id, log.project_id, log.theme_id) == (1, 1, 1)

    r = c.get("/worklog/new?task_id=1")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/worklog/page/{log.id}")
    assert ctx.TaskWorkLog.query.count() == 1


def test_latest_worklog_is_opened(ctx) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 1, 10)))
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 3, 10)))
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 2, 10)))
    ctx.db.session.commit()
    c = ctx.app.test_client()
    assert c.get("/worklog/new?task_id=1").headers["Location"].endswith("/worklog/page/2")
    assert c.get("/api/task/1").get_json()["latest_worklog_id"] == 2


def test_create_task_without_project(ctx) -> None:
    c = ctx.app.test_client()
    data = {"title": "free", "scheduled_start": "2026-12-05T10:00", "scheduled_end": "2026-12-05T11:00"}
    assert c.post("/task/new", data=data).status_code == 302
    r = c.post("/task/new", data=data | {"title": "ajax"}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.get_json()["result"] == "success"
    assert ctx.Task.query.filter(ctx.Task.title.in_(["free", "ajax"])).count() == 2


def test_pages_render(ctx) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 1, 10), memo="m"))
    ctx.db.session.commit()
    c = ctx.app.test_client()
    for url in ["/calendar", "/gantt", "/worklogs", "/worklog/edit/1", "/worklog/page/1", "/worklog/new"]:
        assert c.get(url).status_code == 200, url
    html = c.get("/gantt").get_data(as_text=True)
    assert 'id="editTaskModal"' in html and 'id="addTaskModal"' in html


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


def test_relative_db_filename(tmp_path, monkeypatch) -> None:
    import sys

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TASKAPP_DB", "plain.db")
    sys.modules.pop("app", None)
    import app as m

    with m.app.app_context():
        m.db.create_all()
    assert (tmp_path / "plain.db").exists()
    sys.modules.pop("app", None)
