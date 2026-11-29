import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave


SAMPLE_RATE = 16_000
CLIP_FRAMES = 8 * SAMPLE_RATE
STEP_FRAMES = 6 * SAMPLE_RATE
PCM = ["-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"]


def audio_input():
    if sys.platform == "darwin":
        return "avfoundation"
    if sys.platform == "win32":
        return "dshow"
    raise ValueError("この録音コマンドはmacOSとWindowsに対応しています")


def devices():
    kind = audio_input()
    target = "" if kind == "avfoundation" else "dummy"
    # ffmpegは機器一覧を書き出した後、入力がないため終了する。
    subprocess.run(["ffmpeg", "-hide_banner", "-f", kind, "-list_devices", "true", "-i", target])


def record_command(path, device, seconds=None, *, progress=None):
    if path.suffix.lower() != ".wav":
        raise ValueError("録音の出力先は.wavを指定してください")
    kind = audio_input()
    address = f":{device}" if kind == "avfoundation" else f"audio={device}"
    limit = ["-t", str(seconds)] if seconds is not None else []
    if seconds is not None and seconds < 1:
        raise ValueError("録音秒数は1以上を指定してください")
    updates = ["-nostats", "-stats_period", "0.25", "-progress", str(progress)] if progress else []
    # 自動録音の指定時間は、入力デバイスの時刻差を含めず音声サンプル数で測る。
    timestamps = ["-af", "asetpts=N/SR/TB"] if progress and seconds is not None else []
    return ["ffmpeg", "-hide_banner", "-n", *updates, "-f", kind, "-i", address,
            *timestamps, *limit, *PCM, str(path.resolve())]


def record(path, device, seconds):
    command = record_command(path, device, seconds)
    path.parent.mkdir(parents=True, exist_ok=True)
    print("録音を開始します。終了するには q を押してください。", file=sys.stderr)
    subprocess.run(command, check=True)


def split_audio(path, directory):
    clips = []
    with wave.open(str(path), "rb") as audio:
        frames = audio.getnframes()
        for start in range(0, frames, STEP_FRAMES):
            end = min(start + CLIP_FRAMES, frames)
            audio.setpos(start)
            name = directory / f"{len(clips) + 1:04d}.wav"
            with wave.open(str(name), "wb") as clip:
                clip.setparams(audio.getparams())
                clip.writeframes(audio.readframes(end - start))
            clips.append((name, start / SAMPLE_RATE, end / SAMPLE_RATE))
            if end == frames:
                break
    return clips


def transcribe(source, engine, model, device, *, download_apple_assets=False):
    if download_apple_assets and engine != "apple":
        raise ValueError("--download-apple-assets はAppleの文字起こしで指定してください")
    with tempfile.TemporaryDirectory(prefix="meeting-notes-") as home:
        directory = Path(home)
        normalized = directory / "normalized.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-i", str(source.resolve()), "-vn", *PCM, str(normalized)],
            check=True,
        )
        clips = split_audio(normalized, directory)
        if not clips:
            raise ValueError("録音に音声データがありません")
        if engine == "apple":
            if sys.platform != "darwin":
                raise ValueError("Appleの文字起こしはmacOSで実行してください")
            binary = directory / "apple-asr"
            subprocess.run(
                ["xcrun", "swiftc", "-target", "arm64-apple-macosx26.0",
                 "-module-cache-path", str(directory / "module-cache"),
                 "-parse-as-library", str(Path(__file__).with_name("apple.swift")), "-o", str(binary)],
                check=True,
            )
            command = [str(binary)] + (["--install-assets"] if download_apple_assets else [])
        else:
            if model is None or not model.is_file() or model.suffix.lower() != ".gguf":
                raise ValueError("--modelには取得済みのspeech.cpp対応GGUFファイルを指定してください")
            command = [
                "speech", "asr", str(model.resolve()), "--format", "json", "--device", device,
            ]

        outputs = []
        # Windowsのコマンドライン長を超えないように区間をまとめる。
        for offset in range(0, len(clips), 48):
            result = subprocess.run(
                [*command, *(str(clip[0]) for clip in clips[offset:offset + 48])],
                check=True, stdout=subprocess.PIPE, encoding="utf-8",
            )
            outputs.extend(json.loads(line) for line in result.stdout.splitlines() if line.strip())
        if len(outputs) != len(clips):
            raise ValueError("文字起こしの応答数が音声区間の数と一致しません")
        segments = []
        for index, (clip, output) in enumerate(zip(clips, outputs, strict=True), 1):
            if not isinstance(output, dict) or not isinstance(output.get("text"), str):
                raise ValueError("文字起こしの応答形式が一致しません")
            if engine == "speechcpp" and (
                output.get("stop") != "complete" or not isinstance(output.get("file"), str)
                or Path(output["file"]).name != clip[0].name
            ):
                raise ValueError("speech.cppが異なる音声区間または不完全な結果を返しました")
            if text := output["text"].strip():
                segments.append({"id": index, "start": clip[1], "end": clip[2], "text": text})
        if not segments:
            raise ValueError("文字起こしできた発言がありません")
        return {"engine": engine, "segments": segments}
