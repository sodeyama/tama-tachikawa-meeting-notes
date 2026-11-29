import json
import os
from pathlib import Path
import subprocess
import tempfile

from meeting_notes import minutes


def summary_schema():
    fields = {
        "text": {"type": "string"},
        "evidence_id": {"type": "integer"},
        "evidence_quote": {"type": "string"},
    }
    sections = {}
    for section in minutes.SECTIONS:
        properties = dict(fields)
        if section == "presentations":
            properties["presenter"] = {"type": "string"}
        if section == "todos":
            properties.update({key: {"type": ["string", "null"]} for key in ("owner", "due")})
        sections[section] = {"type": "array", "items": {
            "type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False,
        }}
    return {"type": "object", "properties": sections, "required": list(sections),
            "additionalProperties": False}


def agent_environment(provider):
    names = {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "XDG_CONFIG_HOME"}
    if provider == "codex":
        names.update({"CODEX_HOME", "CODEX_API_KEY", "OPENAI_API_KEY"})
    else:
        names.update({"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY"})
    # 会議本文を渡すプロセスに Webhook や他用途の認証情報を継承しない。
    return {name: value for name, value in os.environ.items() if name in names or name.startswith("LC_")}


def summarize(provider, prompt):
    with tempfile.TemporaryDirectory(prefix="tama-summary-") as temporary:
        root = Path(temporary)
        schema = json.dumps(summary_schema())
        if provider == "codex":
            schema_file = root / "minutes.schema.json"
            answer = root / "minutes.json"
            schema_file.write_text(schema, encoding="utf-8")
            command = [
                "codex", "--no-daemon", "--ask-for-approval", "never", "exec",
                "--ignore-user-config", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                "--disable", "shell_tool", "--disable", "plugins", "-c", 'web_search="disabled"',
                "--output-schema", str(schema_file), "--output-last-message", str(answer), "-",
            ]
        else:
            command = [
                "claude", "--print", "--restricted", "--no-session-persistence", "--disable-slash-commands",
                "--tools", "", "--strict-mcp-config", "--disallowedTools", "mcp__*",
                "--output-format", "json", "--json-schema", schema,
            ]
        try:
            result = subprocess.run(command, input=prompt, text=True, encoding="utf-8", cwd=root,
                                    env=agent_environment(provider), capture_output=True, timeout=900)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"{provider} の議事録作成が時間内に完了しませんでした") from None
        response = {}
        if provider == "claude" and result.stdout.lstrip().startswith("{"):
            response = json.loads(result.stdout)
            message = str(response.get("result", "")).lower()
            if response.get("is_error") and ("weekly limit" in message or "usage limit" in message):
                raise RuntimeError("Claude Code の利用上限に達しています")
        if result.returncode:
            raise RuntimeError(f"{provider} の議事録作成に失敗しました。CLIのログインと利用枠を確認してください")
        if provider == "codex":
            return minutes.read_json(answer)
        if response.get("is_error") or "structured_output" not in response:
            raise ValueError("Claude Code の応答に議事録JSONがありません")
        return response["structured_output"]
