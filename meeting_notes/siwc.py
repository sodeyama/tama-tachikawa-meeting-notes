import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import secrets
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import uuid
import webbrowser

from meeting_notes import http


AUTH = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
NEW_CLIENT = "dynamic_agent_client"
PROFILE = Path.home() / ".tama-tachikawa-meeting-notes" / "chatgpt.json"


def save_profile(profile):
    PROFILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=PROFILE.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(profile, stream)
        temporary.replace(PROFILE)
    finally:
        temporary.unlink(missing_ok=True)


def browser_callback(params, state):
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(3)
            super().setup()

        def log_message(self, *_):
            # OAuthのコードをアクセスログに流さない。
            pass

        def do_GET(self):
            try:
                path = urlsplit(self.path)
                args = parse_qs(path.query, max_num_fields=24)
            except ValueError:
                self.send_error(400)
                return
            if (
                path.path != "/auth/callback" or args.get("state") != [state]
                or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
            ):
                self.send_error(400)
                return
            result.update(args)
            body = "認証の応答を受け取りました。ブラウザを閉じてターミナルを確認してください。".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        redirect = f"http://127.0.0.1:{server.server_port}/auth/callback"
        query = urlencode({**params, "redirect_uri": redirect})
        if not webbrowser.open(f"{AUTH}/api/accounts/authorize?{query}"):
            raise RuntimeError("システムのブラウザを開けません")
        server.timeout = 1
        stop = time.monotonic() + 180
        while not result and time.monotonic() < stop:
            server.handle_request()
    if not result or "error" in result or not result.get("code") or len(result["code"]) != 1:
        raise RuntimeError("ChatGPTのサインインまたは同意を確認できませんでした")
    return result, redirect


def authenticate():
    try:
        import jwt
    except ImportError:
        raise RuntimeError("ChatGPT連携には python -m pip install -e '.[chatgpt]' が必要です") from None

    profile = json.loads(PROFILE.read_text(encoding="utf-8")) if PROFILE.exists() else {}
    if not isinstance(profile, dict):
        raise ValueError("ChatGPT登録ファイルの形式を確認してください")
    if "host_id" not in profile:
        profile["host_id"] = f"urn:uuid:{uuid.uuid4()}"
        save_profile(profile)
    client = profile.get("client_id", NEW_CLIENT)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    registration = {"agent_name_hint": "Tama Tachikawa Meeting Notes"} if client == NEW_CLIENT else {}
    params = {
        **registration,
        "client_id": client, "ext_agent_host_id": profile["host_id"],
        "response_type": "code", "scope": f"openid profile email offline_access resource.invoke {PLAN_SCOPE}",
        "resource": RESOURCE, "state": state, "nonce": nonce,
        "code_challenge_method": "S256", "code_challenge": challenge,
    }
    print("ブラウザでChatGPTにサインインし、利用枠の使用に同意してください。", file=sys.stderr)
    callback, redirect = browser_callback(params, state)
    issued = callback.get("client_id", [client])
    if (
        len(issued) != 1 or not re.fullmatch(r"oaiapp_[A-Za-z0-9_-]+", issued[0])
        or (client != NEW_CLIENT and issued[0] != client)
    ):
        raise RuntimeError("OpenAIから発行されたアプリIDを確認できません")
    client = issued[0]
    profile["client_id"] = client
    save_profile(profile)

    tokens = http.read_json(
        f"{AUTH}/api/accounts/oauth/token", service="OpenAI認証",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=urlencode({
            "grant_type": "authorization_code", "client_id": client,
            "code": callback["code"][0], "code_verifier": verifier,
            "redirect_uri": redirect, "resource": RESOURCE,
        }).encode(),
    )
    identity = tokens.get("id_token")
    try:
        if not isinstance(identity, str):
            raise ValueError
        keys = jwt.PyJWKClient(f"{AUTH}/.well-known/jwks.json", timeout=10)
        claims = jwt.decode(
            identity, keys.get_signing_key_from_jwt(identity).key, algorithms=["RS256"],
            issuer=AUTH, audience=client, options={"require": ["exp", "sub", "nonce"]},
        )
    except (jwt.PyJWTError, ValueError):
        raise RuntimeError("ChatGPTのIDトークンを検証できません") from None
    if not isinstance(claims["nonce"], str) or not hmac.compare_digest(claims["nonce"], nonce):
        raise RuntimeError("ChatGPTの認証要求が一致しません")
    subject = hashlib.sha256(claims["sub"].encode()).hexdigest()
    if profile.get("subject_hash", subject) != subject:
        raise RuntimeError("初回に登録したChatGPTアカウントと一致しません")
    profile["subject_hash"] = subject
    save_profile(profile)
    scopes = tokens.get("scope")
    if not isinstance(scopes, str) or PLAN_SCOPE not in scopes.split():
        raise RuntimeError("ChatGPT利用枠の使用が許可されていません")
    access = tokens.get("access_token")
    if not isinstance(access, str) or not re.fullmatch(r"[A-Za-z0-9._~-]+", access):
        raise RuntimeError("ChatGPTのアクセストークンを確認できません")
    return {"Authorization": f"Bearer {access}"}


def completed_text(stream):
    chunks, data = [], []
    deadline = time.monotonic() + 180
    for raw in stream:
        if time.monotonic() >= deadline:
            raise RuntimeError("ChatGPTの要約が制限時間内に完了しませんでした")
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line and data:
            payload = "\n".join(data)
            data.clear()
            if payload == "[DONE]":
                break
            event = json.loads(payload)
            if not isinstance(event, dict):
                raise ValueError("OpenAIのストリーム形式が一致しません")
            kind = event.get("type")
            if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
                chunks.append(event["delta"])
            elif kind == "response.completed":
                if text := "".join(chunks).strip():
                    return text
                break
            elif kind in {"error", "response.failed", "response.incomplete"}:
                raise RuntimeError("ChatGPTの要約が完了しませんでした。契約枠と利用状況を確認してください")
    raise RuntimeError("ChatGPTから完了済みの本文を受け取れませんでした")


def summarize(prompt, model):
    headers = authenticate()
    catalog = http.read_json(f"{RESOURCE}/models", service="OpenAI", headers=headers)
    choices = [
        entry["slug"] for entry in catalog.get("models", [])
        if isinstance(entry, dict) and entry.get("visibility") == "list" and isinstance(entry.get("slug"), str)
    ]
    if not choices or (model and model not in choices):
        raise ValueError("このChatGPTアカウントの利用可能モデル: " + ", ".join(choices))
    selected = model or ("gpt-6.2-sol" if "gpt-6.2-sol" in choices else choices[0])
    print(f"選択したChatGPTモデル: {selected}", file=sys.stderr)
    payload = {
        "model": selected, "input": [{"role": "user", "content": prompt}],
        "store": False, "stream": True,
    }
    with http.request(
        f"{RESOURCE}/responses", service="OpenAI", headers={**headers, "Content-Type": "application/json"},
        data=json.dumps(payload, ensure_ascii=False).encode(), timeout=45,
    ) as stream:
        return completed_text(stream)
