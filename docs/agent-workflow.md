# 議事録の自動実行

リポジトリのルートで実行する。Codex からは `--provider codex`、Claude Code からは `--provider claude` を使う。

## 依頼を実行する

- 会議の文脈で「録音して投稿しといて」「1時間分お願い」と頼まれたら、録音から議事録の作成・投稿までをまとめて開始する。「1時間」は `--seconds 3600`。「録音して投稿」だけなら事前設定の `TAMA_MEETING_SECONDS` を使う。どちらもなく音声ファイルも渡されていなければ、予定の録音時間を確認する。
- 投稿先には設定済みの `run/discord.env.op` を使う。テスト用チャンネルを指定されたときは `run/discord-test.env.op` を使う。`DISCORD_CHANNEL_ID` と `DISCORD_WEBHOOK_URL` の参照は設定ファイルに入れておく。別の宛先を指定されたら対応する設定を使い、分からなければ先に確認する。Webhook URL 本体は読んだ結果を表示しない。
- マイクは設定済みの `TAMA_MEETING_DEVICE` を使う。未設定なら `python3 -m meeting_notes devices` で調べ、内蔵マイクが1つなら `--device 番号` で指定する。どの入力を使うか判断できない場合は利用者に確認する。録音と共有については参加者に事前に伝えておく。

```sh
op run --env-file=run/discord.env.op -- \
  python3 -m meeting_notes auto-start --provider codex --seconds 3600 --publish
```

録音済みのファイルを渡された場合は `--seconds` の代わりに `--audio ファイル` を使う。議事録の作成や下書きだけを依頼されたら `--publish` を外す。録音だけを依頼されたら `record-start --device 番号` を使い、時間を指定された場合は `--seconds` を付ける。

既存の下書きについて「投稿して」と頼まれた場合は、その `discord.md` を `post --channel-id チャンネルID --receipt 同じディレクトリ/post.receipt.json` に渡し、確認済みの Webhook 設定で送る。

## 結果を確認する

勉強会のミニ発表は、名前が発言にある場合に「発表」欄へ載る。実践のコツは「Tips」欄にまとまり、感想や「今度試したい」は決定事項やToDoに入れない。

開始したら、録音時間・投稿先・ジョブのディレクトリを伝える。許可された投稿は自動で行い、途中の確認メッセージを挟まない。実行中も別の応答や作業ができる。録音だけを早めに終えて議事録の処理に進む場合は `record-stop`。

進捗や結果は `python3 -m meeting_notes auto-status --job ディレクトリ` で確認する。引数なしなら最後に開始したジョブを表示する。`posted` は Discord から本文が読み戻せた状態なので、その `url` を返す。`ready` は下書き完成。`failed` や `interrupted` の場合はエラーと保存先を伝え、投稿結果が不明なら `post.receipt.json` を確認する。同じ投稿を再確認するときは既存の受領記録を使う。
