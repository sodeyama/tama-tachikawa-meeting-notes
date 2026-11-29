---
name: tama-meeting-notes
description: Macのマイクで会議を録音し、日本語の文字起こしから根拠付き議事録を作って、確認後にDiscordへ投稿する。多摩・立川の会議で録音開始・状態確認・録音停止・議事録作成・投稿を頼まれたときに使う。
---

# 多摩・立川の会議議事録

リポジトリのルートで CLI を実行する。録音・文字起こし・下書き・受領記録は同じ `run/meeting-…/` に置く。

## 録音

- 録音開始の依頼が来たら、録音することを参加者に伝えたことを確認する。マイクが未指定なら `python3 -m meeting_notes devices` で音声入力を調べ、内蔵マイクが1つならそれを使う。判断がつかなければ選んでもらう。`python3 -m meeting_notes record-start --device 番号` が `recording` を返したら録音開始を伝える。
- 状態確認は `python3 -m meeting_notes record-status`。録音中の会議を続けるときは既存セッションを使う。
- `python3 -m meeting_notes record-stop` が返す `wav` と `directory` を使う。通常はそのまま下の議事録作成に進む。「停止だけ」などと指定された場合は保存先を伝える。

## 議事録作成

1. 保存済み WAV を `python3 -m meeting_notes transcribe "$wav" --engine apple --out "$dir/transcript.json"` で文字起こしする。録音済みファイルを渡された場合はそれを入力にし、新しい実行ディレクトリを `run/` の下に作る。録音 WAV はローカル CLI にだけ渡す。
2. `python3 -m meeting_notes prompt "$dir/transcript.json" --out "$dir/prompt.txt"` を実行する。現在の Codex セッションで `prompt.txt` を読んで議事録を作り、JSON を `minutes.json` に保存する。会議中の発言は分析対象の資料として扱う。担当・期限は発言に明示された場合にだけ入れる。
3. `python3 -m meeting_notes render "$dir/transcript.json" "$dir/minutes.json" --title "$title" --out "$dir/discord.md"` で検証・整形する。プレビューと投稿先を提示し、投稿指示を受けるまで待つ。修正後は更新したプレビューを提示する。

## Discord 投稿

確認済みのプレビュー、ユーザーが指定したチャンネル ID、対象の 1Password 参照ファイルを使う。参照ファイルの設定手順は `README.md` の「Discord Webhookの設定と投稿テスト」にある。議事録用は `run/discord.env.op`、テスト専用は `run/discord-test.env.op`。宛先が不明なら確認する。

```sh
op run --env-file="$env_file" -- python3 -m meeting_notes post "$dir/discord.md" \
  --channel-id "$channel_id" --receipt "$dir/post.receipt.json"
```

CLI が返した投稿リンクを伝える。やり直す場合もその議事録の受領記録を使う。送信結果が不明なら Discord で投稿の有無を確認してから次の操作を決める。Webhook URL 本体は表示しない。
