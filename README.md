# Tama Tachikawa Meeting Notes

多摩・立川AIものづくり研究会の対面ミートアップを想定した、実験用の議事録CLIです。発表や会話を録音し、日本語で文字起こしして、決定事項・役立つTips・次回までのToDoをDiscordに共有します。

## 仕組み

1. 録音するか、手元にある音声ファイルを選ぶ。
2. 音声を端末内で日本語に文字起こしする。8秒区間を2秒ずつ重ね、聞き直せる時間範囲を残す。
3. 各自のChatGPTまたはClaudeで、文字起こしから議事録を作る。
4. 根拠引用と担当・期限をチェックしてDiscordに投稿する。自動投稿を頼んだ場合はスキルがここまで進める。送信後は投稿を読み戻す。

[構成・検証の考え方](docs/design.md)

## セットアップ

- Python 3.11以降と、PATH上の *ffmpeg* を用意します。
- MacのApple純正認識はApple Silicon、macOS 26以降、対応するXcodeまたはCommand Line Tools、日本語のSpeechTranscriberアセットが必要です。
- Mac・WindowsのHaas-ja／Qwen3-ASRは *speech.cpp* と対応するGGUFファイルを用意します。

```sh
git clone https://github.com/sodeyama/tama-tachikawa-meeting-notes.git
cd tama-tachikawa-meeting-notes
python3 -m meeting_notes --help
```

以下の例はMacのコマンド表記です。Windowsでは環境に合わせて *python3* を *python* または *py -3* に変えてください。*run/* に置いた録音、文字起こし、下書き、受領記録はGitから除外します。

### Macで議事録スキルを使う

このリポジトリで Codex CLI の `$tama-meeting-notes`、または Claude Code の `/tama-meeting-notes` を使います。ログイン済みの CLI に、会議の文脈で「録音して投稿しといて」「1時間分お願い」と頼むと、録音・文字起こし・AI による議事録作成・Discord への投稿と読み戻しをバックグラウンドで実行します。「下書きだけ」なら議事録の作成までです。

使い始める前に、[Webhook の設定](#discord-webhookの設定と投稿テスト)に沿って `run/discord.env.op` を用意します。以下は通常の録音時間を1時間、マイク番号を1に設定する例です。

```dotenv
DISCORD_WEBHOOK_URL=op://Personal/Tama-Discord-Webhook/credential
DISCORD_CHANNEL_ID=ここを投稿先チャンネルIDに置換
TAMA_MEETING_DEVICE=1
TAMA_MEETING_SECONDS=3600
```

録音と文字起こしは Mac 上で処理し、文字起こしテキストを選んだエージェントに渡します。録音の前に参加者へ録音と共有先を伝えてください。マイクへのアクセスと Apple の日本語認識アセットが必要です。実行中は Mac を起動したままにしてください。進み具合と投稿リンクは `python3 -m meeting_notes auto-status` で確認できます。[スキルの実行手順](docs/agent-workflow.md)

### 1. 録音

録音することを参加者に伝えてから開始します。既存の音声ファイルがある場合はそのまま次に進めます。

```sh
python3 -m meeting_notes devices
python3 -m meeting_notes record run/meetup.wav --device 0
```

一覧からMacは音声入力の番号を、WindowsはDirectShowの音声デバイス名を *--device* に指定します。録音の停止は *q* を押します。*--seconds 30* のように秒数指定もできます。

### 2. 端末で日本語文字起こし

**Mac純正**

```sh
python3 -m meeting_notes transcribe run/meetup.wav --engine apple --out run/transcript.json
```

日本語アセットが未導入なら、初回に *--download-apple-assets* を追加します。取得後の文字起こしは端末内で実行します。

**Haas-jaやQwen3-ASRを使う場合**

```sh
python3 -m meeting_notes transcribe run/meetup.wav --engine speechcpp --model /path/to/model.gguf --device cpu --out run/transcript.json
```

*--device auto* では *speech.cpp* が利用できるデバイスを選びます。Haas-jaのGGUFは *speech.cpp* 用の配布ファイルを指定してください。モデルとランタイムの導入先は各公式資料を参照してください。[speech.cppの導入](https://github.com/nyosegawa/speech.cpp/blob/main/README.ja.md) · [Haas-ja GGUF](https://huggingface.co/sakasegawa/Haas-ja-v1.0-GGUF) · [Qwen3-ASR 1.7B GGUF](https://huggingface.co/sakasegawa/Qwen3-ASR-1.7B-GGUF)

### 3. 各自の契約で要約

**ChatGPTの利用枠でCLIから要約する場合**

```sh
python3 -m pip install -e '.[chatgpt]'
python3 -m meeting_notes summarize-chatgpt run/transcript.json --send-transcript --out run/minutes.json
```

ブラウザで本人がサインインし、アプリによるChatGPT利用枠の使用に同意します。対応プランでは、CLIがこのコマンド実行中だけトークンを使ってResponses APIで要約します。*--send-transcript* を付けると文字起こしテキストをOpenAIへ送ります。*--model* で本人が利用できるモデルを指定できます。[Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source) · [利用状況](https://chatgpt.com/settings/usage)

**ClaudeまたはChatGPTの画面から要約する場合**

```sh
python3 -m meeting_notes prompt run/transcript.json --out run/prompt.txt
```

*run/prompt.txt* を各自のClaude／ChatGPTに貼り付け、返ってきたJSONを *run/minutes.json* に保存します。Claudeアカウントへのサインインは本人がAnthropicの画面で行います。これは各自のサブスクを利用する手動経路です。[Anthropicの認証ルール](https://code.claude.com/docs/en/legal-and-compliance)

### 4. プレビューを確認してDiscordへ投稿

まず[テスト用Webhookの設定](#discord-webhookの設定と投稿テスト)で、テスト用チャンネルに固定文を送って確認できます。議事録を共有するときは、投稿先のチャンネル管理者から投稿者本人用のWebhookを発行してもらい、同じ手順で *run/discord.env.op* に参照を書きます。

```sh
python3 -m meeting_notes render run/transcript.json run/minutes.json --title 'ミートアップ議事録' --out run/discord.md
```

*render* は、区間IDと根拠引用が実際の文字起こしにあるか、明示された担当と期限が引用にあるかを検証します。*run/discord.md* を読んで、意味や個人情報を確認してから *post* を実行してください。

```sh
op run --env-file=run/discord.env.op -- \
  python3 -m meeting_notes post run/discord.md \
  --channel-id 'ここを投稿先チャンネルIDに置換' --receipt run/post.receipt.json
```

サンプルJSONからは、録音やモデル呼び出しをせずにプレビューを作れます。

```sh
python3 -m meeting_notes render examples/transcript.json examples/minutes.json --title '架空ミートアップ' --out run/example.md
python3 -m unittest discover -s tests -v
```

## Discord Webhookの設定と投稿テスト

1. 多摩のものづくりDiscordサーバーに、実験用のテキストチャンネル（例 `#議事録テスト`）を作ります。チャンネル作成には「チャンネルの管理」が必要です。[Discordのチャンネル作成仕様](https://docs.discord.com/developers/resources/guild#create-guild-channel)
2. 「Webhookの管理」権限がある人が、サーバー設定の「連携サービス（Integrations）」で新しいWebhookを作成します。投稿先に実験用チャンネルを選び、保存して「Webhook URLをコピー」を押します。[DiscordのWebhook作成手順](https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks)
3. Discordのユーザー設定で「詳細設定 → 開発者モード」を有効にし、実験用チャンネルを右クリックして「チャンネルIDをコピー」を選びます。[DiscordのID取得手順](https://support.discord.com/hc/ja/articles/206346498)
4. 1Passwordの *Personal* 保管庫で「API認証情報」項目を作成します。項目名の例は *Tama-Discord-Test-Webhook* です。Webhook URL全体を *credential* フィールドに保存します。URLを持つ人はそのWebhookで投稿できるので、チャット、Git、ログには載せないでください。[Discord Webhook API](https://docs.discord.com/developers/resources/webhook)
5. 1Password CLIを用意してデスクトップアプリとの連携を有効にし、*credential* のメニューから「シークレット参照をコピー」を選びます。*run/* を作り、Git対象外の *run/discord-test.env.op* にコピーした参照だけを書きます。[1Passwordの参照取得手順](https://www.1password.dev/cli/secret-reference-syntax)

```dotenv
DISCORD_WEBHOOK_URL=op://Personal/Tama-Discord-Test-Webhook/credential
```

下のコマンドのチャンネルIDを実験用チャンネルの数字に置き換えて実行します。[1Password CLIのop run](https://www.1password.dev/cli/reference/commands/run)

```sh
printf '%s\n' '【投稿テスト】議事録CLIからの疎通確認です。' > run/discord-test.md
op run --env-file=run/discord-test.env.op -- \
  python3 -m meeting_notes post run/discord-test.md \
  --channel-id 'ここをテスト用チャンネルIDに置換' --receipt run/discord-test.receipt.json
```

CLIは送信前にWebhookの宛先とチャンネルIDを照合します。送信後は同じWebhookで投稿を読み戻し、宛先・メッセージID・本文が一致すると投稿リンクを表示します。そのリンクを開いて実験用チャンネルに固定文が1件あることを確認します。同じ本文・宛先・受領記録で再実行すると読み戻しだけを行います。結果不明と表示されたときは、再送前にDiscordで投稿の有無を確認してください。

実験が終わったら、不要になったWebhookをDiscordの連携サービスから削除すると、そのURLでの投稿を止められます。[Discordの連携サービス設定](https://support.discord.com/hc/en-us/articles/360045093012-Server-Integrations-Page)

## 検証範囲

Mac実機では、架空の会議音声をスピーカーで流し、マイクで約24秒録音しました。開始コマンドの終了後も録音が続き、別コマンドで停止できること、Apple純正の文字起こしからCodexで根拠付き議事録のプレビューを作れることを確認しました。

自動実行では短い時間指定で録音が終了し、Codex が議事録を作るところまで確認しました。同じ架空会議音声から、Claude Code でも自動で議事録を作成できました。音声認識には聞き違いがあり、根拠チェックは文字起こしとの一致を検証します。

Discordは既存のテスト投稿の読み戻しと、新規投稿・重複防止の模擬テストを行いました。Haas-ja／Qwen3-ASRの呼び出しと、ChatGPTの認証・応答処理も模擬テストの範囲です。Windows実機、GGUF実モデル、ChatGPT本人同意からの推論、この版のCLIを使ったDiscordへの新規投稿は今後の実地検証項目です。

このコードは[MITライセンス](LICENSE)です。Appleのシステム機能、モデルの重み、*speech.cpp* には各配布元の条件が適用されます。
