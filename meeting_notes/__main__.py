import argparse
import json
from pathlib import Path
import subprocess
import sys

from meeting_notes import audio, discord, minutes


def parser():
    root = argparse.ArgumentParser(description="対面会議を日本語で文字起こしし、議事録をDiscordへ投稿します")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("devices", help="録音デバイスを表示")
    recording = commands.add_parser("record", help="マイクからWAVを録音")
    recording.add_argument("output", type=Path)
    recording.add_argument("--device", required=True, help="Macの音声入力番号、またはWindowsのデバイス名")
    recording.add_argument("--seconds", type=int, help="省略時は q で停止")
    start = commands.add_parser("record-start", help="Macで録音をバックグラウンド開始")
    start.add_argument("--device", required=True, help="Macの音声入力番号")
    start.add_argument("--seconds", type=int, help="録音時間（秒）。省略時は record-stop で終了")
    commands.add_parser("record-status", help="最後に開始したMacの録音状態を表示")
    commands.add_parser("record-stop", help="Macの録音を停止してWAVを保存")
    auto = commands.add_parser("auto-start", help="Macで録音から議事録作成・Discord投稿までバックグラウンド実行")
    auto.add_argument("--provider", choices=("codex", "claude"), required=True)
    source = auto.add_mutually_exclusive_group()
    source.add_argument("--seconds", type=int, help="録音時間（秒）。省略時は TAMA_MEETING_SECONDS")
    source.add_argument("--audio", type=Path, help="録音済み音声ファイルを使う")
    auto.add_argument("--device", help="Macの音声入力番号。省略時は TAMA_MEETING_DEVICE")
    auto.add_argument("--title", default="ミートアップ議事録")
    auto.add_argument("--channel-id", help="投稿先チャンネルID。省略時は DISCORD_CHANNEL_ID")
    auto.add_argument("--publish", action="store_true", help="作成した議事録をDiscordに投稿する")
    auto_status = commands.add_parser("auto-status", help="自動処理の状態・結果を表示")
    auto_status.add_argument("--job", type=Path, help="開始時に表示されたディレクトリ。省略時は最後に開始したジョブ")
    asr = commands.add_parser("transcribe", help="ローカルで日本語を文字起こし")
    asr.add_argument("audio", type=Path)
    asr.add_argument("--out", required=True, type=Path)
    asr.add_argument("--engine", choices=("apple", "speechcpp"), required=True)
    asr.add_argument("--model", type=Path, help="speech.cpp用の取得済みGGUF")
    asr.add_argument("--device", default="auto", help="speech.cpp用デバイス。CPUなら cpu")
    asr.add_argument("--download-apple-assets", action="store_true", help="未導入のApple日本語アセットの取得を許可")
    prompt = commands.add_parser("prompt", help="ClaudeやChatGPTに渡す要約プロンプトを作成")
    prompt.add_argument("transcript", type=Path)
    prompt.add_argument("--out", required=True, type=Path)
    summarize = commands.add_parser("summarize-chatgpt", help="本人のChatGPT契約で要約")
    summarize.add_argument("transcript", type=Path)
    summarize.add_argument("--out", required=True, type=Path)
    summarize.add_argument("--model", help="本人のアカウントで利用できるモデル")
    summarize.add_argument("--send-transcript", action="store_true", help="文字起こしをOpenAIに送信することを確認")
    render = commands.add_parser("render", help="根拠付き議事録を検証し、Discord用プレビューを作成")
    render.add_argument("transcript", type=Path)
    render.add_argument("minutes", type=Path)
    render.add_argument("--title", required=True)
    render.add_argument("--out", required=True, type=Path)
    post = commands.add_parser("post", help="確認済みプレビューをDiscordへ投稿して読み戻し")
    post.add_argument("draft", type=Path)
    post.add_argument("--channel-id", required=True)
    post.add_argument("--receipt", required=True, type=Path)
    return root


def main():
    args = parser().parse_args()
    try:
        match args.command:
            case "devices":
                audio.devices()
            case "record":
                audio.record(args.output, args.device, args.seconds)
            case "auto-start" | "auto-status":
                if sys.platform != "darwin":
                    raise ValueError("議事録の自動処理はMacで実行してください")
                from meeting_notes import automation

                root = Path("run")
                result = automation.start(root, args) if args.command == "auto-start" else automation.status(root, args.job)
                print(json.dumps(result, ensure_ascii=False))
            case "record-start" | "record-status" | "record-stop":
                if sys.platform != "darwin":
                    raise ValueError("バックグラウンド録音はMacで実行してください")
                from meeting_notes import recording

                root = Path("run")
                if args.command == "record-start":
                    result = recording.start(root, args.device, args.seconds)
                elif args.command == "record-status":
                    result = recording.status(root)
                else:
                    result = recording.stop(root)
                print(json.dumps(result, ensure_ascii=False))
            case "transcribe":
                if args.out.exists():
                    raise FileExistsError(f"出力先は使用済みです: {args.out}")
                data = audio.transcribe(
                    args.audio, args.engine, args.model, args.device,
                    download_apple_assets=args.download_apple_assets,
                )
                minutes.save_text(args.out, json.dumps(data, indent=2, ensure_ascii=False))
            case "prompt":
                minutes.save_text(args.out, minutes.make_prompt(minutes.read_json(args.transcript)))
            case "summarize-chatgpt":
                if not args.send_transcript:
                    raise ValueError("OpenAIへ文字起こしを送るには --send-transcript を指定してください")
                if args.out.exists():
                    raise FileExistsError(f"出力先は使用済みです: {args.out}")
                from meeting_notes import siwc

                transcript = minutes.read_json(args.transcript)
                generated = siwc.summarize(minutes.make_prompt(transcript), args.model)
                minutes.save_text(args.out, generated)
                minutes.validate_minutes(transcript, minutes.read_json(args.out))
            case "render":
                draft = minutes.render(minutes.read_json(args.transcript), minutes.read_json(args.minutes), args.title)
                minutes.save_text(args.out, draft)
            case "post":
                print(discord.post(args.draft, args.channel_id, args.receipt))
    except (ValueError, OSError, subprocess.CalledProcessError, RuntimeError) as error:
        if isinstance(error, subprocess.CalledProcessError):
            error = f"{Path(error.cmd[0]).name} が終了コード{error.returncode}で失敗しました"
        print(f"エラー: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
