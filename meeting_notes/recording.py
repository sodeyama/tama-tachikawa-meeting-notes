import errno
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import wave

from meeting_notes import audio


CURRENT = ".recording-current"
LOCK = ".recording.lock"
POLL_INTERVAL = 0.1
START_TIMEOUT = 15
STOP_TIMEOUT = 10


def current_directory(root):
    try:
        name = (root / CURRENT).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    if not name.startswith("meeting-") or Path(name).name != name:
        raise ValueError("現在の録音ディレクトリを確認できません")
    return root.resolve() / name


def progress_at(directory):
    try:
        with (directory / "progress").open("rb") as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 4096))
            lines = stream.read().splitlines()
    except FileNotFoundError:
        return False

    for line in reversed(lines):
        key, _, value = line.partition(b"=")
        if key == b"out_time_us" and value.isdigit() and int(value) > 0:
            return True
    return False


def is_running(root, directory):
    with (root / LOCK).open("a") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return current_directory(root) == directory
    return False


def status_at(root, directory):
    if directory is None:
        return {"status": "idle"}

    wav = directory / "recording.wav"
    result = {"directory": str(directory), "log": str(directory / "ffmpeg.log")}
    if is_running(root, directory):
        return {**result, "status": "recording" if progress_at(directory) else "starting"}
    if (directory / "complete").is_file():
        try:
            with wave.open(str(wav)) as stream:
                if stream.getnframes() > 0:
                    return {**result, "status": "stopped", "wav": str(wav),
                            "seconds": stream.getnframes() / stream.getframerate()}
        except (FileNotFoundError, EOFError, wave.Error):
            pass
    return {**result, "status": "failed"}


def status(root):
    return status_at(root, current_directory(root))


def send_stop(directory):
    try:
        fd = os.open(directory / "control", os.O_WRONLY | os.O_NONBLOCK)
    except OSError as error:
        if error.errno == errno.ENXIO:
            return
        raise
    with os.fdopen(fd, "wb", buffering=0) as control:
        try:
            control.write(b"q")
        except BrokenPipeError:
            pass


def start(root, device, seconds=None):
    root.mkdir(parents=True, exist_ok=True)
    with (root / LOCK).open("a") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("すでに録音中です。record-status で確認してください") from None

        directory = Path(tempfile.mkdtemp(prefix="meeting-", dir=root.resolve()))
        wav = directory / "recording.wav"
        fifo = directory / "control"
        os.mkfifo(fifo, 0o600)
        command = audio.record_command(wav, device, seconds=seconds, progress=directory / "progress")
        pointer = root / (CURRENT + ".tmp")
        pointer.write_text(directory.name + "\n", encoding="utf-8")
        pointer.replace(root / CURRENT)
        with (directory / "ffmpeg.log").open("wb") as log:
            # 制御用 FIFO と排他ロックを引き継ぎ、開始コマンドの終了後も録音する。
            with os.fdopen(os.open(fifo, os.O_RDWR | os.O_NONBLOCK), "rb") as control:
                process = subprocess.Popen(
                    [sys.executable, "-m", "meeting_notes.recording", str(directory),
                     str(lease.fileno()), *command],
                    stdin=control, stdout=log, stderr=log, start_new_session=True,
                    pass_fds=(lease.fileno(),),
                )

        deadline = time.monotonic() + START_TIMEOUT
        while process.poll() is None and time.monotonic() < deadline:
            if progress_at(directory):
                threading.Thread(target=process.wait, daemon=True).start()
                return {"status": "recording", "directory": str(directory),
                        "log": str(directory / "ffmpeg.log")}
            time.sleep(POLL_INTERVAL)

        if process.poll() is None:
            send_stop(directory)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        raise RuntimeError(f"マイク入力を確認できません。ログを確認してください: {directory / 'ffmpeg.log'}")


def stop_at(root, directory):
    result = status_at(root, directory)
    if result["status"] in {"starting", "recording"}:
        send_stop(directory)
        deadline = time.monotonic() + STOP_TIMEOUT
        while time.monotonic() < deadline:
            result = status_at(root, directory)
            if result["status"] not in {"starting", "recording"}:
                break
            time.sleep(POLL_INTERVAL)
    if result["status"] == "stopped":
        return result
    if result["status"] == "idle":
        raise ValueError("停止する録音がありません")
    raise RuntimeError(f"録音の保存を確認できません。状態とログを確認してください: {result['log']}")


def stop(root):
    return stop_at(root, current_directory(root))


def supervise(directory, lease_fd, command):
    result = subprocess.run(command, pass_fds=(lease_fd,), check=False)
    if result.returncode == 0:
        (directory / "complete").touch()
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(supervise(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]))
