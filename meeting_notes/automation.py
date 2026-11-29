import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from meeting_notes import agents, audio, discord, minutes, recording


STATE = "automation.json"
ACTIVE = {"recording", "transcribing", "summarizing", "posting"}


def save_state(directory, stage, **details):
    state = {"status": stage, "directory": str(directory), **details}
    temporary = directory / (STATE + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(directory / STATE)
    return state


def status(root, job=None):
    if job is None:
        candidates = root.glob(f"meeting-*/{STATE}")
        last = max(candidates, default=None, key=lambda path: path.parent.stat().st_birthtime)
        if last is None:
            return {"status": "idle"}
        job = last.parent
    directory = job.resolve()
    if directory.parent != root.resolve() or not directory.name.startswith("meeting-"):
        raise ValueError("run/ にある議事録ジョブを指定してください")
    with (directory / "automation.lock").open("a") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return minutes.read_json(directory / STATE)
        state = minutes.read_json(directory / STATE)
        if state["status"] in ACTIVE:
            state.update(status="interrupted", error="ジョブが中断しました。再送前に投稿受領記録を確認してください")
        return state


def start(root, args):
    if not shutil.which(args.provider):
        raise ValueError(f"{args.provider} CLI とログインを用意してください")
    webhook = os.environ.pop("DISCORD_WEBHOOK_URL", "")
    channel = args.channel_id or os.environ.get("DISCORD_CHANNEL_ID", "")
    source = args.audio.resolve() if args.audio else None
    seconds = args.seconds
    device = args.device or os.environ.get("TAMA_MEETING_DEVICE")
    if source is None:
        if seconds is None and os.environ.get("TAMA_MEETING_SECONDS"):
            seconds = int(os.environ["TAMA_MEETING_SECONDS"])
        if not device or seconds is None or seconds < 1:
            raise ValueError("マイク番号と録音する秒数を指定するか、既定値を設定してください")
    elif not source.is_file():
        raise ValueError("指定された音声ファイルが見つかりません")
    if args.publish:
        webhook = discord.webhook_url(webhook)
        discord.target_guild(webhook, channel)
    else:
        webhook = ""

    if source is None:
        capture = recording.start(root, device, seconds)
        directory = Path(capture["directory"])
    else:
        root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="meeting-", dir=root.resolve()))
    details = {"provider": args.provider, "title": args.title, "channel_id": channel if webhook else None,
               "seconds": seconds if source is None else None}
    try:
        with (directory / "automation.lock").open("a") as lease, (directory / "automation.log").open("wb") as log:
            fcntl.flock(lease, fcntl.LOCK_EX)
            initial = save_state(directory, "recording" if source is None else "transcribing", **details)
            process = subprocess.Popen(
                [sys.executable, "-m", "meeting_notes.automation", str(directory)],
                stdin=subprocess.PIPE, stdout=log, stderr=log, text=True, encoding="utf-8",
                start_new_session=True, pass_fds=(lease.fileno(),),
            )
            threading.Thread(target=process.wait, daemon=True).start()
            # URL は専用のパイプで受け渡し、設定ファイルや子プロセスの環境に残さない。
            with process.stdin as stream:
                json.dump({"details": details, "source": str(source) if source else None,
                           "webhook": webhook}, stream, ensure_ascii=False)
    except (OSError, ValueError):
        if source is None:
            recording.stop_at(root, directory)
        save_state(directory, "failed", error="自動処理を起動できませんでした", **details)
        raise
    return initial


def wait_for_audio(directory, seconds):
    root = directory.parent
    deadline = time.monotonic() + seconds + 30
    while time.monotonic() < deadline:
        capture = recording.status_at(root, directory)
        if capture["status"] == "stopped":
            return Path(capture["wav"])
        if capture["status"] == "failed":
            raise RuntimeError("録音が終了せず、WAVを確定できませんでした")
        time.sleep(0.5)
    recording.stop_at(root, directory)
    raise RuntimeError("指定時間内に録音が終了しませんでした")


def make_draft(transcript, provider, title):
    prompt = minutes.make_prompt(transcript)
    prompt += ("\nDiscordに1件で共有します。重要なものを優先して全体で17件までとし、"
               "発表3件、決定事項6件、Tips3件、ToDo8件をそれぞれ上限にします。"
               "各項目のtextは60文字以内を目安に簡潔に書いてください。")
    for attempt in range(2):
        try:
            summary = agents.summarize(provider, prompt)
            draft = minutes.render(transcript, summary, title)
            discord.validate_length(draft)
            return summary, draft
        except ValueError:
            if attempt:
                raise
            prompt += "\n引用と区間IDを厳密に照合し、短い表現で要点をまとめてください。"


def run_job(directory, job):
    details = job["details"]
    try:
        path = Path(job["source"]) if job["source"] else wait_for_audio(directory, details["seconds"])
        save_state(directory, "transcribing", **details)
        transcript = audio.transcribe(path, "apple", None, "auto")
        minutes.save_text(directory / "transcript.json", json.dumps(transcript, ensure_ascii=False, indent=2))
        save_state(directory, "summarizing", **details)
        summary, draft = make_draft(transcript, details["provider"], details["title"])
        minutes.save_text(directory / "minutes.json", json.dumps(summary, ensure_ascii=False, indent=2))
        preview = directory / "discord.md"
        minutes.save_text(preview, draft)
        if job["webhook"]:
            save_state(directory, "posting", preview=str(preview), **details)
            url = discord.post(preview, details["channel_id"], directory / "post.receipt.json", webhook=job["webhook"])
            return save_state(directory, "posted", url=url, preview=str(preview), **details)
        return save_state(directory, "ready", preview=str(preview), **details)
    except subprocess.CalledProcessError as error:
        message = f"{Path(error.cmd[0]).name} が終了コード{error.returncode}で失敗しました"
    except (OSError, ValueError, RuntimeError) as error:
        message = str(error)
    return save_state(directory, "failed", error=message, **details)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    job = json.load(sys.stdin)
    # ノートPCのアイドルスリープで録音が途中終了しないようジョブ実行中だけ抑止する。
    with subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as keep_awake:
        try:
            run_job(directory, job)
        finally:
            keep_awake.terminate()
