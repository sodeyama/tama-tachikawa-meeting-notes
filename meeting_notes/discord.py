import hashlib
import json
import os
import re
from urllib.parse import urlsplit

from meeting_notes import http


ID = r"[0-9]{17,22}"


OPTIONS = {"service": "Discord", "headers": {"User-Agent": "DiscordBot (https://github.com/sodeyama/tama-tachikawa-meeting-notes, 0.1.0)"}}


def webhook_url(raw=None):
    raw = (os.environ.get("DISCORD_WEBHOOK_URL", "") if raw is None else raw).strip()
    url = urlsplit(raw)
    path = re.fullmatch(rf"/api/(?:v[0-9]+/)?webhooks/({ID})/([A-Za-z0-9._-]+)", url.path)
    if url.scheme != "https" or url.netloc != "discord.com" or not path or url.query or url.fragment:
        raise ValueError("DISCORD_WEBHOOK_URLにDiscord公式のIncoming Webhook URLを指定してください")
    return f"https://discord.com/api/v10/webhooks/{path[1]}/{path[2]}"


def target_guild(url, channel_id):
    if not re.fullmatch(ID, channel_id):
        raise ValueError("投稿先のチャンネルIDを数字で指定してください")
    webhook = http.read_json(url, **OPTIONS)
    guild_id = webhook.get("guild_id", "")
    if (
        webhook.get("type") != 1 or webhook.get("channel_id") != channel_id
        or not isinstance(guild_id, str) or not re.fullmatch(ID, guild_id)
    ):
        raise ValueError("Webhookの宛先が指定したDiscordチャンネルと一致しません")
    return guild_id


def validate_length(message):
    if not 0 < len(message.strip().encode("utf-16-le")) // 2 <= 2000:
        raise ValueError("Discordへ投稿する本文は1〜2000文字に調整してください")


def post(draft, channel_id, receipt, *, webhook=None):
    if not re.fullmatch(ID, channel_id):
        raise ValueError("投稿先のチャンネルIDを数字で指定してください")
    message = draft.read_text(encoding="utf-8-sig").strip()
    validate_length(message)
    digest = hashlib.sha256(message.encode("utf-8")).hexdigest()
    url = webhook_url(webhook)
    guild_id = target_guild(url, channel_id)

    receipt.parent.mkdir(parents=True, exist_ok=True)
    marker = {"channel_id": channel_id, "sha256": digest}
    if receipt.exists():
        previous = json.loads(receipt.read_text(encoding="utf-8"))
        if any(previous.get(key) != value for key, value in marker.items()):
            raise ValueError("この受領記録は別の宛先または本文に使われています")
        message_id = previous.get("message_id")
        if not isinstance(message_id, str) or not re.fullmatch(ID, message_id):
            raise ValueError("前回の送信結果が不明です。Discordを確認してください。再送は行いません")
    else:
        # 結果不明時に同じ受領記録から再送しない。
        with receipt.open("x", encoding="utf-8") as stream:
            json.dump({**marker, "status": "sending"}, stream)
        payload = {"content": message, "allowed_mentions": {"parse": []}}
        sent = http.read_json(
            url + "?wait=true", service="Discord",
            headers={**OPTIONS["headers"], "Content-Type": "application/json"},
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )
        message_id = sent.get("id", "")
        if sent.get("channel_id") != channel_id or not isinstance(message_id, str) or not re.fullmatch(ID, message_id):
            raise ValueError("送信応答の宛先またはメッセージIDを確認できません")
        receipt.write_text(json.dumps({**marker, "message_id": message_id}), encoding="utf-8")

    posted = http.read_json(f"{url}/messages/{message_id}", **OPTIONS)
    if posted.get("channel_id") != channel_id or posted.get("id") != message_id or posted.get("content") != message:
        raise ValueError("Discordから取得した投稿の宛先、IDまたは本文が一致しません")
    permalink = f"https://discord.com/channels/{guild_id}/{channel_id}/{message_id}"
    receipt.write_text(
        json.dumps({**marker, "message_id": message_id, "status": "verified", "url": permalink}, indent=2) + "\n",
        encoding="utf-8",
    )
    return permalink
