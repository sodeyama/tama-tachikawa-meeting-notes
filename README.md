# Tama Tachikawa Meeting Notes

多摩・立川AIものづくり研究会の対面ミートアップを想定した、実験用の議事録CLIです。発表や会話を録音し、日本語で文字起こしして、決定事項・役立つTips・次回までのToDoをDiscordに共有します。

## 仕組み

1. 録音するか、手元にある音声ファイルを選ぶ。
2. 音声を端末内で日本語に文字起こしする。8秒区間を2秒ずつ重ね、聞き直せる時間範囲を残す。
3. 各自のChatGPTまたはClaudeで、文字起こしから議事録を作る。
4. 根拠引用と担当・期限をチェックし、プレビューを読んでからDiscordに投稿する。送信後は投稿を読み戻す。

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

```sh
python3 -m meeting_notes render run/transcript.json run/minutes.json --title 'ミートアップ議事録' --out run/discord.md
python3 -m meeting_notes post run/discord.md --channel-id 'ここを投稿先チャンネルIDに置換' --receipt run/post.receipt.json
```

- *render* は、区間IDと根拠引用が実際の文字起こしにあるか、明示された担当と期限が引用にあるかを検証します。*run/discord.md* を読んで、意味や個人情報を確認してから *post* を実行してください。
- チャンネル管理者が発行した、投稿者本人用のWebhook URLを *DISCORD_WEBHOOK_URL* に設定します。1Password等からプロセスへ渡し、Gitやログに載せないでください。*--channel-id* には、そのチャンネルでコピーしたIDを指定します。
- *post* は送信前にWebhookとチャンネルIDを照合し、送信後は同じWebhookで本文を取得します。同じ受領記録での再実行は読み戻しだけを行います。通信断などで結果不明と出た場合はDiscord側の状態を確認してください。

1Password CLIを使う場合は、個人用の *.env.op* に *DISCORD_WEBHOOK_URL=op://Personal/議事録Webhook/credential* のように参照を記入し、*op run --env-file=.env.op --* の後ろに上の *python3 -m meeting_notes post ...* を続けます。項目名は自身の登録に合わせて変えます。

サンプルJSONだけでプレビューを作れます。この操作で録音、モデル呼び出し、Discord投稿は発生しません。

```sh
python3 -m meeting_notes render examples/transcript.json examples/minutes.json --title '架空ミートアップ' --out run/example.md
python3 -m unittest discover -s tests -v
```

## 初版の検証範囲

Mac実機では架空の会議音声をApple純正の経路で文字起こしし、CLIから既存のDiscordテスト投稿を実際に読み戻しました。Haas-ja／Qwen3-ASRの呼び出しは模擬実行、ChatGPTは認証と応答処理の模擬テストを行いました。Windows実機、GGUF実モデル、ChatGPT本人同意からの推論、この版のCLIを使ったDiscordへの新規投稿は今後の実地検証項目です。

このコードは[MITライセンス](LICENSE)です。Appleのシステム機能、モデルの重み、*speech.cpp* には各配布元の条件が適用されます。
