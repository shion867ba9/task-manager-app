import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

STYLES = ("openai", "anthropic")
ENV_KEYS = ("LLM_API_STYLE", "LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL")
OPTIONAL_KEYS = ("LLM_AUTH_HEADER", "LLM_EXTRA_HEADERS", "LLM_MAX_TOKENS", "LLM_TIMEOUT")


class LLMError(Exception):
    pass


RETRIES = 2
MAX_RETRY_WAIT = 30.0


def retry_delay(retry_after: str | None, attempt: int) -> float:
    try:
        wait = float(retry_after) if retry_after else 0.0
    except ValueError:
        wait = 0.0
    if wait <= 0:
        wait = 2.0 * (2**attempt) + random.uniform(0, 1)
    return min(wait, MAX_RETRY_WAIT)


@dataclass
class LLMConfig:
    style: str
    base_url: str
    api_key: str
    model: str
    auth_header: str = ""
    extra_headers: dict[str, str] = field(default_factory=dict)
    max_tokens: int = 8000
    timeout: float = 120.0


def load_env_file(path: str) -> None:
    # .env を読む（既に環境変数にある値は上書きしない）
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip().removeprefix("export ").strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ.setdefault(key, value)


def missing_keys() -> list[str]:
    return [key for key in ENV_KEYS if not os.environ.get(key, "").strip()]


def get_config() -> LLMConfig | None:
    if missing_keys():
        return None
    style = os.environ["LLM_API_STYLE"].strip().lower()
    if style not in STYLES:
        raise LLMError(f"LLM_API_STYLE は {' / '.join(STYLES)} のどちらかにしてください（現在: {style}）")
    try:
        extra = json.loads(os.environ.get("LLM_EXTRA_HEADERS") or "{}")
        if not isinstance(extra, dict):
            raise ValueError
    except ValueError:
        raise LLMError('LLM_EXTRA_HEADERS は {"ヘッダ名": "値"} の形の JSON にしてください') from None
    return LLMConfig(
        style=style,
        base_url=os.environ["LLM_BASE_URL"].strip().rstrip("/"),
        api_key=os.environ["LLM_API_KEY"].strip(),
        model=os.environ["LLM_MODEL"].strip(),
        auth_header=os.environ.get("LLM_AUTH_HEADER", "").strip(),
        extra_headers={str(k): str(v) for k, v in extra.items()},
        max_tokens=int(positive_number("LLM_MAX_TOKENS", 8000, whole=True)),
        timeout=positive_number("LLM_TIMEOUT", 120),
    )


def positive_number(key: str, default: float, whole: bool = False) -> float:
    raw = (os.environ.get(key) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw) if whole else float(raw)
    except ValueError:
        value = 0
    if value <= 0:
        kind = "正の整数" if whole else "正の数"
        raise LLMError(f"{key} は{kind}にしてください（現在: {raw}）")
    return value


def is_configured() -> bool:
    try:
        return get_config() is not None
    except LLMError:
        return True  # 設定はあるが誤りがある。ボタンは出して、押したときに理由を見せる


def describe() -> dict[str, object]:
    # 設定画面用。キーの中身は出さない
    values = {key: os.environ.get(key, "").strip() for key in ENV_KEYS + OPTIONAL_KEYS}
    shown = {key: ("（設定済み）" if key == "LLM_API_KEY" and value else value) for key, value in values.items()}
    return {"values": shown, "missing": missing_keys(), "required": ENV_KEYS, "optional": OPTIONAL_KEYS}


def endpoint(config: LLMConfig) -> str:
    base = config.base_url
    if config.style == "openai":
        return base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    if base.endswith("/messages"):
        return base
    return f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"


def build_request(config: LLMConfig, system: str, user: str) -> tuple[dict[str, str], dict[str, object]]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if config.style == "openai":
        headers[config.auth_header or "Authorization"] = (
            config.api_key if config.auth_header else f"Bearer {config.api_key}"
        )
        body: dict[str, object] = {
            "model": config.model,
            "max_tokens": config.max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
    else:
        headers[config.auth_header or "x-api-key"] = config.api_key
        headers["anthropic-version"] = "2023-06-01"
        body = {
            "model": config.model,
            "max_tokens": config.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
    headers.update(config.extra_headers)
    return headers, body


def extract_text(config: LLMConfig, payload: dict) -> str:
    if config.style == "openai":
        choices = payload.get("choices") or []
        if not choices:
            raise LLMError(f"応答に choices がありません: {json.dumps(payload, ensure_ascii=False)[:300]}")
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        text = content or ""
        truncated = choices[0].get("finish_reason") == "length"
    else:
        if payload.get("stop_reason") == "refusal":
            raise LLMError("モデルがこの依頼への応答を見送りました（stop_reason: refusal）")
        blocks = payload.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        truncated = payload.get("stop_reason") == "max_tokens"
    if not text.strip():
        raise LLMError(f"応答に本文がありません: {json.dumps(payload, ensure_ascii=False)[:300]}")
    if truncated:
        raise LLMError("応答が上限で途中までになりました。LLM_MAX_TOKENS を大きくしてください")
    return text


def complete(system: str, user: str, config: LLMConfig | None = None) -> str:
    config = config or get_config()
    if config is None:
        raise LLMError(f".env に未設定の項目があります: {', '.join(missing_keys())}")
    headers, body = build_request(config, system, user)
    data = json.dumps(body).encode("utf-8")
    raw = ""
    for attempt in range(RETRIES + 1):
        request = urllib.request.Request(endpoint(config), data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=config.timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            # 混雑(429)とサーバ側の一時的な失敗だけ、間隔を空けて再試行する
            if (e.code == 429 or e.code >= 500) and attempt < RETRIES:
                time.sleep(retry_delay(e.headers.get("Retry-After"), attempt))
                continue
            try:
                detail = json.dumps(json.loads(detail), ensure_ascii=False)
            except ValueError:
                pass
            raise LLMError(f"HTTP {e.code}（{endpoint(config)}）: {detail[:500]}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise LLMError(f"接続できませんでした（{endpoint(config)}）: {getattr(e, 'reason', e)}") from None
    try:
        payload = json.loads(raw)
    except ValueError:
        raise LLMError(f"応答が JSON ではありません: {raw[:300]}") from None
    return extract_text(config, payload)
