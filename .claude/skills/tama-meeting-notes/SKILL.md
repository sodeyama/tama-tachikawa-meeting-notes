---
name: tama-meeting-notes
description: Macで会議を録音し、文字起こしと議事録作成からDiscordへの投稿まで自動実行する。会議の文脈で「録音して投稿しといて」「1時間分お願い」、録音済み会議の議事録作成、進捗確認を頼まれたときに使う。
---

# 多摩・立川の会議議事録

リポジトリの `docs/agent-workflow.md` を読み、Claude Code 用の `--provider claude` で実行する。会議の文脈で投稿まで頼まれた場合は自動投稿を開始する。録音だけや下書きだけなら、指定された工程で止める。
