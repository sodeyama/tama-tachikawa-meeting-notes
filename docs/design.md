# 設計と検証の考え方

多摩・立川AIものづくり研究会の対面イベントで、発表の要点、別の人も使えるTips、次回までのToDoを短く持ち帰るための試作です。議事録の投稿者が録音と下書きを確認してから、対象のDiscordチャンネルへ送ります。

## 音声とテキストの境界

| 工程 | データと実行先 |
| --- | --- |
| 録音とファイル取り込み | 端末内。CLIはffmpegでmacOSのAVFoundationまたはWindowsのDirectShowからWAVを作る |
| 文字起こし | 端末内。MacはSwiftのSpeechAnalyzerとSpeechTranscriber、共通経路はspeech.cppで取得済みのGGUFを読む |
| 要約 | 本人のChatGPT利用枠で公式APIを使うか、本人がClaude／ChatGPTへプロンプトを貼り付ける。渡すのは文字起こし |
| 投稿 | 投稿者がレビューした本文を、登録したチャンネル専用のIncoming Webhookへ送る |

Apple純正の認識結果は録音環境によって発言が大きく抜ける場合があったため、最初の実装は8秒・2秒重複の区間で処理する。時間表示は認識した区間の範囲であり、語単位の時刻ではない。重複区間から同じ決定事項を複数抽出した場合はレビューでまとめる。Haas-jaとQwen3-ASRの実会議での比較は別に行う。

文字起こしには区間ID・開始秒・終了秒・発言を記録する。議事録の各項目は1つの区間IDと完全一致の引用を持つ。CLIは引用が存在するか、担当・期限の表記が引用に含まれるかを検証する。引用が議事録の意味を正しく裏付けているかは投稿者が確認する。区間をまたぐ決定や発言の訂正、話者分離、長時間会議の比較は今後の実験対象。

## 各自のサブスクを使う

ChatGPTはOpenAIが公開している、ユーザー端末で動くOSS向けのSign in with ChatGPT経路を使う。ブラウザで本人が同意し、ループバックで応答を受ける。毎回の認証でPKCE・state・nonceを用い、IDトークンを署名・発行者・対象アプリで検証してから、利用枠の権限がある場合だけ推論する。公式のモデル一覧から選び、Responsesの完了イベントまで読み取る。トークンは実行中だけ保持し、再登録を避けるクライアントIDと、アカウント一致確認用の不透明な識別情報だけをユーザーのホームに保存する。[OpenAIの登録と認証](https://developers.openai.com/siwc/token-sharing-open-source/sign-in) · [推論仕様](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)

Claudeは本人がAnthropicのアプリへテキストを渡し、返ったJSONを取り込む。第三者アプリでのClaude.ai認証や契約枠の代理利用に関する提供元の条件に沿う。[Anthropicの公式条件](https://code.claude.com/docs/en/legal-and-compliance)

## Discord

固定チャンネルへの投稿にはIncoming Webhookを使う。チャンネル管理者が投稿者ごとにWebhookを発行し、利用者が自分のURLを保管する。利用を止めるときは管理者が該当のWebhookを削除する。送信前にチャンネルIDを照合し、意図しない通知を抑止し、送信後にメッセージID・チャンネル・本文を照合する。[Discord Webhook API](https://docs.discord.com/developers/resources/webhook)
