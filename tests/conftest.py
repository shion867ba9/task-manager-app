import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKAPP_DB", str(tmp_path / "test.db"))
    sys.modules.pop("app", None)
    import app as m

    with m.app.app_context():
        m.db.create_all()
        pj = m.Project(name="P1", color="#FFB3BA")
        m.db.session.add(pj)
        m.db.session.commit()
        th = m.Theme(name="T1", project_id=pj.id)
        m.db.session.add(th)
        m.db.session.commit()
        for i in range(3):
            m.db.session.add(
                m.Task(
                    title=f"task{i + 1}",
                    project_id=pj.id,
                    theme_id=th.id,
                    scheduled_start=datetime(2026, 12, 1, 10 + i),
                    scheduled_end=datetime(2026, 12, 1, 11 + i),
                )
            )
        m.db.session.commit()
        yield m
        m.db.session.remove()
