[English](platform-features.en.md) | [简体中文](platform-features.md) | [繁體中文](platform-features.zh-TW.md) | [日本語](platform-features.ja.md) | [Русский](platform-features.ru.md)

# メールプラットフォーム特性ドキュメント

EmailAdapter は SMTP/IMAP プロトコルに基づくメールアダプターで、メールの送信・受信・処理に対応します。

---

## ドキュメント情報

- 対応モジュールバージョン: 4.3.2
- メンテナー: ErisPulse
- 最終更新: 2026-11-10

## 基本情報

- プラットフォーム概要：標準 SMTP/IMAP プロトコルでメールを送受信する汎用アダプター
- アダプター名：EmailAdapter
- マルチアカウント対応：複数のメールボックスアカウントを同時設定可能
- 接続方式：IMAP ロングポーリング受信 + SMTP 送信
- 認証方式：メールアドレス + パスワード/認証コード
- OneBot12 互換：OneBot12 形式メッセージの送信に対応

## 設定説明

### グローバル設定（EmailAdapter）

| 設定項目 | 型 | デフォルト値 | 説明 |
|--------|------|--------|------|
| `imap_server` | str | `imap.example.com` | デフォルト IMAP サーバーアドレス |
| `imap_port` | int | `993` | デフォルト IMAP ポート |
| `smtp_server` | str | `smtp.example.com` | デフォルト SMTP サーバーアドレス |
| `smtp_port` | int | `465` | デフォルト SMTP ポート |
| `ssl` | bool | `true` | デフォルトで SSL を有効にするか |
| `timeout` | int | `30` | デフォルト接続タイムアウト（秒） |
| `poll_interval` | int | `60` | IMAP ポーリング間隔（秒） |
| `max_retries` | int | `3` | 接続失敗時の最大再試行回数 |

### アカウント設定（EmailAdapter.accounts）

各アカウントは独立したメールボックスに対応します。アカウント級設定はグローバル設定より優先されます。

```toml
[EmailAdapter.accounts.default]
email = "user@example.com"
password = "your-password-or-auth-code"
imap_server = "imap.example.com"    # 任意。空欄でグローバルデフォルトを使用
imap_port = 993                      # 任意
smtp_server = "smtp.example.com"    # 任意
smtp_port = 465                      # 任意
ssl = true                           # 任意
timeout = 30                         # 任意
enabled = true

[EmailAdapter.accounts.backup]
email = "backup@example.com"
password = "another-password"
enabled = true
```

## v5 パラダイム更新（4.2.0）

- **Api DSL 最小セット**：get_self_info（メールアドレス）/get_status/get_version/get_supported_actions
- **spawn_background タスク帰属**：IMAP ポーリングタスクは runtime.spawn_background を使用
- **フレームワーク軟依存**：実行時に ErisPulse>=2.7.1 を検出して通知；起動時にバージョンをログ出力
- インポートパスを Core.Bases に更新；_load_accounts は保持（グローバルデフォルト値のマージは本アダプター固有ロジック）

## 標準化アラインメント（4.3.2）

レスポンス構造とエラーコードは API レスポンス規範に準拠します。

### イベントとレスポンスフィールド

- **メッセージイベントのトップレベル `message_id` を補完**：メールの `Message-ID` ヘッダーから取得
- **`Message-ID` のないメールイベント id は uuid にフォールバック**：イベント `id` と `message_id` は空にならず、id 重複による下流の重複排除でイベントが飲み込まれるのを回避
- **`get_self_info` の生データはレスポンストップレベル `email_raw` に配置**；標準フィールドに `user_id`（メールアドレス）を含む

### HTML 送信メソッド

- `.Html(html: str)`：HTML 形式メールを送信
- `.HTML(html: str)`：`.Html()` のエイリアス（標準 Send メソッド命名と一致）

### エラーコード規範

| retcode | 意味 | 説明 |
|---------|------|------|
| 0 | 成功 | — |
| 33001 | ネットワークエラー | SMTP/IMAP 接続系の失敗（タイムアウト、接続拒否など） |
| 34100 | プラットフォーム失敗 | SMTP 拒否（受信者/送信者/データ/認証が拒否）；元エラーは `email_raw` に保持 |
| 10003 | パラメータエラー | パラメータ欠落または無効 |

### アカウントとマルチアカウント

- `Send` は `send_context` を読む（イベントアカウントのフォールバック）：イベントコンテキストから `Send` を呼ぶとデフォルトで送信元アカウントにフォールバック
- マルチアカウント送信は `Send.Using("アカウント名")` で明示指定

---


### 実装済みプラットフォーム能力

- **受信**：IMAP ポーリング受信（本文/HTML/添付をメッセージセグメントに解析）、未読増分検出
- **送信**：SMTP 送信（Subject/Text/Html/Cc/Bcc/ReplyTo/Attachment）、マルチアカウント対応
- **API**：アカウント情報と実行状態（最小セット）；メール撤回/グループなどの概念は非該当

---

## 対応メッセージ送信タイプ

すべての送信メソッドはチェーン構文で実装：

```python
from ErisPulse.Core import adapter
mail = adapter.get("email")

# シンプルなテキストメール
await mail.Send.To("private", "to@example.com").Subject("テスト").Text("内容")

# 添付付き HTML メール
await mail.Send.To("private", "to@example.com") \
    .Subject("HTMLメール") \
    .Cc(["cc1@example.com", "cc2@example.com"]) \
    .Attachment("report.pdf") \
    .Html("<h1>HTMLコンテンツ</h1>")

# Raw_ob12 で標準 OB12 メッセージを送信
await mail.Send.To("private", "to@example.com").Raw_ob12([
    {"type": "text", "data": {"text": "メール本文"}},
    {"type": "file", "data": {"file": "/path/to/attachment.pdf"}},
])

# 送信アカウント指定（マルチアカウント）
await mail.Send.Using("default").To("private", "to@example.com").Text("内容")
```

> 注意：チェーン構文では、パラメータメソッド（Subject / Cc / Attachment など）を送信メソッド（Text / Html / Raw_ob12）より前に呼ぶ必要があります。

### 基本送信メソッド

| メソッド | 説明 |
|------|------|
| `.Text(text: str)` | プレーンテキストメールを送信 |
| `.Html(html: str)` | HTML 形式メールを送信（`.HTML(html)` はエイリアス） |
| `.MergeForward(nodes, title)` | まとめ転送メールを送信（本文は `<details>` 折りたたみ HTML カード、件名はデフォルトでタイトル） |
| `.Raw_ob12(message, **kwargs)` | OneBot12 形式メッセージを送信 |

### チェーン修飾メソッド（self を返し、組み合わせ可能）

| メソッド | 説明 |
|------|------|
| `.Subject(subject: str)` | メール件名を設定 |
| `.Cc(emails: Union[str, List[str]])` | Cc アドレスを設定 |
| `.Bcc(emails: Union[str, List[str]])` | Bcc アドレスを設定 |
| `.ReplyTo(email: str)` | 返信先アドレスを設定 |
| `.Attachment(file, filename: str = None)` | 添付ファイルを追加 |

### OB12 メッセージセグメント逆変換（Raw_ob12）

| OB12 セグメント | 変換後のメール内容 |
|------------|--------------|
| `text` | プレーンテキスト本文 |
| `image` | 画像添付 |
| `video` | 動画添付 |
| `file` | ファイル添付 |
| `audio` | 音声添付 |
| `markdown` | HTML 本文に変換 |

## プラットフォーム固有イベントタイプ

### 主な相違点

1. メールイベントはすべて `message` タイプで、`detail_type` は `private` 固定
2. `user_id` は送信者の**純メールアドレス**、`user_nickname` は送信者の表示名
3. `message` セグメントは標準 OB12 形式（text + file + image セグメント）；`disposition=attachment` パーツは `file` セグメント、`disposition=inline` の `image/*` パーツは `image` セグメントに変換、非画像 inline パーツは変換しない
4. メディアセグメント `data.file` は生 bytes、`data.name` はファイル名、`data.size` はバイト数；`file` セグメントは `data.file_name` も保持（後方互換）；プラットフォーム `file_id` はなく、バイトは `event.get_files()` / `event.get_file()` で直接取得
5. メール件名は `email_subject` 拡張フィールドで取得
6. 完全な生データは `email_raw` フィールドに保持

### 新着メールイベント（email_new）

```json
{
  "id": "<message-id@example.com>",
  "time": 1751990446,
  "type": "message",
  "detail_type": "private",
  "platform": "email",
  "self": {
    "platform": "email",
    "user_id": "bot@example.com"
  },
  "message_id": "<message-id@example.com>",
  "message": [
    {
      "type": "text",
      "data": {
        "text": "メール本文内容"
      }
    }
  ],
  "alt_message": "メール件名",
  "user_id": "sender@example.com",
  "user_nickname": "Saber"
}
```

### 添付付きメール

`data.file` は生 bytes（下の例ではプレースホルダーで表示）：

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "添付をご確認ください"
      }
    },
    {
      "type": "file",
      "data": {
        "file": "<bytes>",
        "name": "document.pdf",
        "file_name": "document.pdf",
        "size": 102400
      }
    }
  ]
}
```

### 画像埋め込みメール

`disposition=inline` の `image/*` パーツは `image` セグメントに変換；ファイル名がない場合は `inline.<サブタイプ>` にフォールバック：

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "画像参照"
      }
    },
    {
      "type": "image",
      "data": {
        "file": "<bytes>",
        "name": "logo.png",
        "size": 20480
      }
    }
  ]
}
```

### 返信メールイベント（email_reply）

メールに `References` または `In-Reply-To` ヘッダーが含まれる場合、`email_raw_type` は `email_reply`：

```json
{
  "email_raw_type": "email_reply",
  "email_raw": {
    "references": "<original-msg-id@example.com>",
    "in_reply_to": "<original-msg-id@example.com>"
  }
}
```

## 拡張フィールド説明

| フィールド | 型 | 説明 |
|------|------|------|
| `email_raw` | dict | 完全な生メールデータ（subject/from/to/date/cc/bcc/text_content/html_content/attachments など） |
| `email_raw_type` | str | 元イベントタイプ：`email_new`（新着メール）または `email_reply`（返信メール） |
| `email_subject` | str | メール件名（簡易アクセス） |
| `email_from` | str | 送信者の純メールアドレス（簡易アクセス） |
| `attachments` | list | 添付データリスト（バイナリ `data` フィールドを含む、後方互換） |

## 標準イベント例

### 完全なメールイベント

```json
{
  "id": "<abc123@example.com>",
  "time": 1751990446,
  "type": "message",
  "detail_type": "private",
  "platform": "email",
  "self": {
    "platform": "email",
    "user_id": "bot@example.com"
  },
  "message_id": "<abc123@example.com>",
  "message": [
    {
      "type": "text",
      "data": {
        "text": "添付をご確認ください"
      }
    },
    {
      "type": "file",
      "data": {
        "file": "<bytes>",
        "name": "document.pdf",
        "file_name": "document.pdf",
        "size": 102400
      }
    }
  ],
  "alt_message": "会議通知",
  "user_id": "sender@example.com",
  "user_nickname": "Sender",
  "email_subject": "会議通知",
  "email_from": "sender@example.com",
  "email_raw": {
    "subject": "会議通知",
    "from": "\"Sender\" <sender@example.com>",
    "to": "<bot@example.com>",
    "date": "Wed, 9 Jul 2026 02:00:46 +0800",
    "message_id": "<abc123@example.com>",
    "references": "",
    "in_reply_to": "",
    "cc": "",
    "bcc": "",
    "text_content": "添付をご確認ください",
    "html_content": "<p>添付をご確認ください</p>",
    "attachments": ["document.pdf"]
  },
  "email_raw_type": "email_new",
  "attachments": [
    {
      "filename": "document.pdf",
      "content_type": "application/pdf",
      "size": 102400,
      "data": "..."
    }
  ]
}
```

## 送信メソッドの戻り値

```json
{
  "status": "ok",
  "retcode": 0,
  "data": {
    "message_id": "<sent-msg-id@example.com>",
    "time": 1751990446
  },
  "message_id": "<sent-msg-id@example.com>",
  "message": "",
  "email_raw": {
    "success": true,
    "message": "Email sent successfully"
  }
}
```

## イベント処理例

```python
from ErisPulse.Core.Event import message

@message.on_message()
async def handle_email(event):
    if event.get("platform") != "email":
        return
    # 送信者の純メールアドレス
    sender = event["user_id"]              # sender@example.com
    
    # 送信者の表示名
    nickname = event.get("user_nickname")  # Sender
    
    # メール件名
    subject = event.get("email_subject")   # 会議通知
    
    # プレーンテキスト本文（最初の text セグメント）
    text = event.get_text()
    
    # 完全な生データ
    raw = event.get("email_raw", {})
    html = raw.get("html_content", "")
    
    # 添付処理（data.file は生 bytes；event.get_files() でも直接取得可）
    for seg in event.get("message", []):
        if seg["type"] in ("file", "image"):
            filename = seg["data"]["name"]
            size = seg["data"]["size"]
    
    # メールに返信
    await event.reply(f"受信しました：{subject}")
```
