import sqlite3
import sys


def test_next_code_skips_reserved_range(ctx) -> None:
    assert ctx.next_code("project") == "P001"
    for code in ["P001", "P007", "P999", "p003", "A-01", "P12x", None]:
        ctx.db.session.add(ctx.Project(name="x", code=code))
    ctx.db.session.commit()
    assert ctx.next_code("project") == "P008"
    assert ctx.next_code("theme") == "T001"


def test_forms_suggest_and_accept_manual_code(ctx) -> None:
    c = ctx.app.test_client()
    assert 'value="P001"' in c.get("/project/new").get_data(as_text=True)
    base = {"description": "", "status": "未着手"}
    c.post("/project/new", data=base | {"name": "本筋", "code": "P001"})
    c.post("/project/new", data=base | {"name": "自由研究", "code": "P999"})
    c.post("/project/new", data=base | {"name": "番号なし", "code": ""})
    codes = {p.name: p.code for p in ctx.Project.query.all()}
    assert (codes["本筋"], codes["自由研究"], codes["番号なし"]) == ("P001", "P999", None)
    assert 'value="P002"' in c.get("/project/new").get_data(as_text=True)

    pj = ctx.Project.query.filter_by(name="番号なし").one()
    html = c.get(f"/project/edit/{pj.id}").get_data(as_text=True)
    assert 'name="code"' in html and 'placeholder="P002"' in html
    c.post(f"/project/edit/{pj.id}", data=base | {"name": "番号なし", "code": "P050"})
    ctx.db.session.expire_all()
    assert ctx.db.session.get(ctx.Project, pj.id).display_name == "P050 番号なし"


def test_quick_create(ctx) -> None:
    c = ctx.app.test_client()
    pj = c.post("/api/project/quick", data={"name": "新規案件"}).get_json()
    assert pj["code"] == "P001" and pj["display_name"] == "P001 新規案件"
    th = c.post("/api/theme/quick", data={"name": "調査", "project_id": pj["id"], "code": "T900"}).get_json()
    assert th["code"] == "T900" and th["project_id"] == pj["id"]
    assert c.get("/api/next_code?kind=theme").get_json()["code"] == "T001"
    assert c.post("/api/project/quick", data={"name": " "}).status_code == 400
    assert ctx.db.session.get(ctx.Project, pj["id"]).color


def test_existing_db_gets_code_column(tmp_path, monkeypatch) -> None:
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE project (id INTEGER PRIMARY KEY, name VARCHAR(100), description VARCHAR(500), progress INTEGER, status VARCHAR(20), scheduled_start DATE, scheduled_end DATE, start_date_actual DATE, end_date_actual DATE, label VARCHAR(100), color VARCHAR(7))")
    con.execute("CREATE TABLE task_work_log (id INTEGER PRIMARY KEY, task_id INTEGER, work_date DATE, start_at DATETIME, end_at DATETIME, work_time FLOAT, status VARCHAR(20), memo VARCHAR(500), project_id INTEGER, theme_id INTEGER, is_pinned BOOLEAN)")
    con.execute("INSERT INTO task_work_log (memo) VALUES ('昔のメモ')")
    con.execute("INSERT INTO project (name) VALUES ('01_既存案件')")
    con.commit()
    con.close()
    monkeypatch.setenv("TASKAPP_DB", str(path))
    sys.modules.pop("app", None)
    import app as m

    with m.app.app_context():
        pj = m.Project.query.one()
        assert pj.code is None and pj.display_name == "01_既存案件"
        assert m.app.test_client().get("/projects").status_code == 200
        assert m.TaskWorkLog.query.one().summary is None
        assert m.app.test_client().get("/worklog/page/1").status_code == 200
        m.db.session.remove()
    sys.modules.pop("app", None)


def test_next_code_never_suggests_reserved_range(ctx) -> None:
    ctx.db.session.add(ctx.Project(name="x", code="P899"))
    ctx.db.session.commit()
    assert ctx.next_code("project") == "P1000"
    ctx.db.session.add(ctx.Project(name="y", code="P1000"))
    ctx.db.session.add(ctx.Project(name="z", code="P950"))
    ctx.db.session.commit()
    assert ctx.next_code("project") == "P1001"
