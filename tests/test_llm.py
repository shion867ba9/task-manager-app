import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import llm
import summarize

MEMO = """田中: 案Aで来月リリースの前提で進めたい
佐藤: 見積は3人月
鈴木: 待って、基盤の更新が先に入るので案Aは動かない
田中: それなら案Bで再見積もり
佐藤が金曜までに再見積もりを出す
予算は未定"""

EXTRACTION = {
    "premises": [{"text": "案Aで来月リリース", "lines": [1]}],
    "turns": [{"text": "基盤の更新が先に入るため案Aは不可になった", "who": "鈴木", "lines": [3]}],
    "conclusions": [{"text": "案Bで再見積もりする", "lines": ["L4"]}],
    "actions": [
        {"text": "再見積もりを出す", "owner": "佐藤", "due": "金曜", "lines": [5]},
        {"text": "関係者に周知する", "owner": "", "due": "", "lines": [99]},
    ],
    "open": [{"text": "予算", "lines": [6]}],
}


class FakeGateway(BaseHTTPRequestHandler):
    calls: list[dict] = []
    status = 200
    fail_first = 0

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).calls.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
        if self.path.endswith("/chat/completions"):
            payload = {"choices": [{"message": {"content": "openai の応答"}, "finish_reason": "stop"}]}
        else:
            payload = {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "anthropic の応答"}], "stop_reason": "end_turn"}
        status = type(self).status
        if type(self).fail_first and len(type(self).calls) <= type(self).fail_first:
            status = 429
        if status != 200:
            payload = {"error": {"message": "キーが違います"}}
        data = json.dumps(payload).encode()
        self.send_response(status)
        if status == 429:
            self.send_header("Retry-After", "0.01")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture()
def gateway(monkeypatch):
    for key in llm.ENV_KEYS + llm.OPTIONAL_KEYS:
        monkeypatch.delenv(key, raising=False)
    FakeGateway.calls = []
    FakeGateway.status = 200
    FakeGateway.fail_first = 0
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    server = HTTPServer(("127.0.0.1", 0), FakeGateway)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def set_env(monkeypatch, style: str, base: str, **extra: str) -> None:
    values = {"LLM_API_STYLE": style, "LLM_BASE_URL": base, "LLM_API_KEY": "secret-key", "LLM_MODEL": "some-model"} | extra
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_not_configured(gateway) -> None:
    assert llm.get_config() is None and not llm.is_configured()
    with pytest.raises(llm.LLMError, match="LLM_API_KEY"):
        llm.complete("s", "u")


def test_openai_style(gateway, monkeypatch) -> None:
    set_env(monkeypatch, "openai", gateway + "/v1", LLM_EXTRA_HEADERS='{"x-team": "t1"}')
    assert llm.complete("sys", "user") == "openai の応答"
    call = FakeGateway.calls[0]
    assert call["path"] == "/v1/chat/completions"
    assert call["headers"]["authorization"] == "Bearer secret-key" and call["headers"]["x-team"] == "t1"
    assert call["body"]["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "user"}]
    assert "temperature" not in call["body"]


def test_anthropic_style_and_custom_auth_header(gateway, monkeypatch) -> None:
    set_env(monkeypatch, "anthropic", gateway)
    assert llm.complete("sys", "user") == "anthropic の応答"
    call = FakeGateway.calls[0]
    assert call["path"] == "/v1/messages" and call["headers"]["x-api-key"] == "secret-key"
    assert call["body"]["system"] == "sys" and call["body"]["messages"] == [{"role": "user", "content": "user"}]

    set_env(monkeypatch, "openai", gateway + "/serving/chat/completions", LLM_AUTH_HEADER="api-key")
    llm.complete("s", "u")
    call = FakeGateway.calls[1]
    assert call["path"] == "/serving/chat/completions" and call["headers"]["api-key"] == "secret-key"
    assert "authorization" not in call["headers"]


def test_errors_are_readable(gateway, monkeypatch) -> None:
    set_env(monkeypatch, "openai", gateway)
    FakeGateway.status = 401
    with pytest.raises(llm.LLMError, match="HTTP 401.*キーが違います"):
        llm.complete("s", "u")
    set_env(monkeypatch, "openai", "http://127.0.0.1:1")
    with pytest.raises(llm.LLMError, match="接続できません"):
        llm.complete("s", "u")
    set_env(monkeypatch, "other", gateway)
    with pytest.raises(llm.LLMError, match="LLM_API_STYLE"):
        llm.complete("s", "u")
    assert "secret-key" not in json.dumps(llm.describe(), ensure_ascii=False)


def test_env_file_does_not_override(tmp_path, monkeypatch) -> None:
    path = tmp_path / ".env"
    path.write_text('# c\nLLM_MODEL="from-file"\nexport LLM_TIMEOUT=30\nLLM_API_STYLE=openai\n')
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_TIMEOUT", raising=False)
    monkeypatch.setenv("LLM_API_STYLE", "anthropic")
    llm.load_env_file(str(path))
    import os

    assert (os.environ["LLM_MODEL"], os.environ["LLM_TIMEOUT"], os.environ["LLM_API_STYLE"]) == ("from-file", "30", "anthropic")
    monkeypatch.delenv("LLM_MODEL")
    monkeypatch.delenv("LLM_TIMEOUT")


def test_two_stage_summary_marks_unverified_items() -> None:
    calls: list[tuple[str, str]] = []

    def fake(system: str, user: str) -> str:
        calls.append((system, user))
        if len(calls) == 1:
            return "```json\n" + json.dumps(EXTRACTION, ensure_ascii=False) + "\n```"
        return "## 要点\n案Bで再見積もりになりました。\n\n## 経緯\n鈴木さんの指摘で前提が変わりました。"

    result = summarize.summarize(MEMO, "鈴木さんの指摘で案Aが消えた", fake, "定例")
    assert result["mode"] == "two_stage" and result["unverified"] == 1
    assert "L3: 鈴木: 待って" in calls[0][1] and "鈴木さんの指摘で案Aが消えた" in calls[0][1]
    assert "<memo>" not in calls[1][1] and "案Bで再見積もりする" in calls[1][1]
    text = result["summary"]
    assert text.startswith("## 要点")
    assert "- 案Bで再見積もりする（根拠: L4）" in text
    assert "- [ ] 再見積もりを出す　担当: 佐藤　期限: 金曜（根拠: L5）" in text
    assert "- [ ] 関係者に周知する（**要確認**" in text
    assert "きっかけ: 鈴木（根拠: L3）" in text and "## 持ち越し・未決\n- 予算（根拠: L6）" in text


def test_falls_back_to_one_shot_when_extraction_is_not_json() -> None:
    replies = iter(["すみません、JSON にできませんでした", "## 要点\n一発で書いたまとめ"])
    result = summarize.summarize(MEMO, "", lambda s, u: next(replies))
    assert result == {"summary": "## 要点\n一発で書いたまとめ", "mode": "one_shot", "unverified": None}


def test_routes(ctx, gateway, monkeypatch) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, start_at=datetime(2026, 12, 1, 10), memo=MEMO))
    ctx.db.session.commit()
    c = ctx.app.test_client()

    html = c.get("/worklog/page/1").get_data(as_text=True)
    assert 'id="summarize-btn"' not in html and 'id="copy-prompt-btn"' in html
    assert c.get("/settings/llm").status_code == 200
    assert c.post("/api/worklog/1/summarize").status_code == 502
    prompt = c.post("/api/worklog/1/summary_prompt", data={"memo": MEMO, "flow_hint": "ヒント"}).get_json()["prompt"]
    assert "L5: 佐藤が金曜までに" in prompt and "ヒント" in prompt and "## 宿題（アクション）" in prompt

    set_env(monkeypatch, "anthropic", gateway)
    assert 'id="summarize-btn"' in c.get("/worklog/page/1").get_data(as_text=True)
    assert c.post("/api/llm/test").get_json() == {"ok": True, "message": "anthropic の応答"}
    result = c.post("/api/worklog/1/summarize", data={"memo": MEMO, "flow_hint": ""}).get_json()
    assert result["mode"] == "one_shot" and result["summary"] == "anthropic の応答"
    assert ctx.db.session.get(ctx.TaskWorkLog, 1).summary is None

    c.post("/worklog/page/1", data={"memo": MEMO, "summary": "直したまとめ", "flow_hint": "ヒント"})
    ctx.db.session.expire_all()
    log = ctx.db.session.get(ctx.TaskWorkLog, 1)
    assert (log.summary, log.flow_hint, log.memo) == ("直したまとめ", "ヒント", MEMO)
    c.post("/worklog/page/1", data={"memo": "メモだけ"})
    ctx.db.session.expire_all()
    assert ctx.db.session.get(ctx.TaskWorkLog, 1).summary == "直したまとめ"

    rows = c.get("/api/worklogs?from=2026-12-01&to=2026-12-01").get_json()
    assert len(rows) == 1 and rows[0]["summary"] == "直したまとめ" and rows[0]["project"] == "P1"
    assert c.get("/api/worklogs?from=2026-12-02").get_json() == []
    assert c.get("/api/worklogs?from=bad").status_code == 400


def test_retries_on_429_then_succeeds(gateway, monkeypatch) -> None:
    set_env(monkeypatch, "openai", gateway)
    FakeGateway.fail_first = 2
    assert llm.complete("s", "u") == "openai の応答"
    assert len(FakeGateway.calls) == 3
    assert llm.retry_delay("5", 0) == 5.0 and llm.retry_delay("999", 0) == llm.MAX_RETRY_WAIT
    assert 2.0 <= llm.retry_delay(None, 0) <= 3.0

    FakeGateway.calls = []
    FakeGateway.fail_first = 5
    with pytest.raises(llm.LLMError, match="HTTP 429"):
        llm.complete("s", "u")
    assert len(FakeGateway.calls) == 3


@pytest.mark.parametrize(
    "extraction",
    ['{"conclusions": 1}', '{"conclusions": "決定"}', '[1, 2]', '{"actions": {"text": "x"}}'],
)
def test_malformed_extraction_falls_back(extraction: str) -> None:
    replies = iter([extraction, "一発のまとめ"])
    assert summarize.summarize(MEMO, "", lambda s, u: next(replies))["mode"] == "one_shot"


def test_odd_but_usable_extraction_is_kept() -> None:
    odd = {
        "conclusions": [{"text": "決定事項", "lines": 4}, {"text": "行が文字列", "lines": "L5"}, {"text": "行が辞書", "lines": {"a": 1}}, "文字列だけ", {"text": None}],
        "actions": None,
        "open": [{"text": "x", "lines": [True, None, [1], 2.5, "abc", 6]}],
    }
    replies = iter([json.dumps(odd, ensure_ascii=False), "## 要点\n本文"])
    result = summarize.summarize(MEMO, "", lambda s, u: next(replies))
    assert result["mode"] == "two_stage" and result["unverified"] == 1
    text = result["summary"]
    assert "- 決定事項（根拠: L4）" in text and "- 行が文字列（根拠: L5）" in text and "- 行が辞書（**要確認**" in text
    assert "- x（根拠: L6）" in text and "文字列だけ" not in text


def test_bad_numeric_settings_do_not_break_pages(ctx, gateway, monkeypatch) -> None:
    ctx.db.session.add(ctx.TaskWorkLog(task_id=1, memo=MEMO))
    ctx.db.session.commit()
    c = ctx.app.test_client()
    for key, value in [("LLM_TIMEOUT", "120s"), ("LLM_MAX_TOKENS", "abc"), ("LLM_MAX_TOKENS", "0"), ("LLM_MAX_TOKENS", "1.5")]:
        set_env(monkeypatch, "openai", gateway, **{key: value})
        with pytest.raises(llm.LLMError, match=key):
            llm.get_config()
        assert c.get("/worklog/page/1").status_code == 200
        assert c.get("/settings/llm").status_code == 200
        assert key in c.post("/api/llm/test").get_json()["message"]
        assert c.post("/api/worklog/1/summarize").status_code == 502
        monkeypatch.delenv(key)
