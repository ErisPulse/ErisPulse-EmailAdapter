[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [Русский](README.ru.md)

<div align="center">

<img src="https://raw.githubusercontent.com/ErisPulse/ErisPulse/main/.github/assets/ErisPulseLogo.png" width="180" alt="ErisPulse-EmailAdapter" />

# ErisPulse-EmailAdapter

**ErisPulse Email アダプター — あらゆるメールボックスをボットに**

<p>
  <a href="https://github.com/ErisPulse/ErisPulse/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License"></a>
  <img src="https://raw.githubusercontent.com/ErisPulse/.github/main/assets/badges/adapter.svg" alt="ErisPulse">
</p>

</div>

---

ErisPulse フレームワーク用メールアダプター。ErisPulse エコシステム内でメールメッセージをイベントとして送受信します。

## 特徴

- **マルチアカウント対応**：複数のメールボックスアカウントを設定でき、それぞれ独立した SMTP/IMAP 設定を持てます
- **グローバル設定**：全アカウントが継承できるグローバル SMTP/IMAP 設定を定義できます
- **メールポーリング**：メールボックスの新着メール（未読）を自動チェックし、標準 ErisPulse イベントに変換します
- **DSL 送信**：標準 ErisPulse `Send` DSL で簡単にメール送信
- **添付ファイル対応**：メール添付ファイルの送受信に対応
- **HTML とプレーンテキスト**：HTML とプレーンテキスト両方のメール内容に対応

## インストール

他の ErisPulse モジュールやアダプターと同様にインストールします：

```bash
epsdk install Email
```

ErisPulse と同じ Python 環境にインストールすれば自動的に検出されます。

## 設定

初回実行後、アダプターが `config.toml` にデフォルト設定ブロックを生成します。実際のメールボックスアカウントの認証情報に更新してください。

### 設定例

```toml
[EmailAdapter.global]
imap_server = "imap.example.com"  # グローバル IMAP サーバー
imap_port = 993                   # IMAP ポート
smtp_server = "smtp.example.com"  # グローバル SMTP サーバー
smtp_port = 465                   # SMTP ポート
ssl = true                        # SSL/TLS 暗号化を使用
timeout = 30                      # 接続タイムアウト（秒）
poll_interval = 10                # メールポーリング間隔（秒）
max_retries = 3                   # 接続失敗時の最大再試行回数

[EmailAdapter.accounts."support@example.com"]
email = "support@example.com"     # アカウントのメールアドレス
password = "yourpassword"         # アカウントのパスワード

[EmailAdapter.accounts."user@example.com"]
email = "user@example.com"
password = "anotherpassword"
```

## 使い方

### メールの送信

標準 ErisPulse `Send` DSL でメールを送信します。受信者には対象のメールアドレスを指定します。

```python
from ErisPulse import sdk

# デフォルトアカウントから送信
await sdk.adapter.mail.Send.To("recipient@example.com").Text("ErisPulse からこんにちは！")

# 特定アカウントから件名付きメールを送信
await sdk.adapter.mail.Send.Using("support@example.com").To("client@company.com") \
    .Subject("重要なお知らせ") \
    .Attachment("document.pdf") \
    .Text("添付のドキュメントをご確認ください。")

# HTML メールを送信
html_content = """
<h1>ようこそ！</h1>
<p>サービスをご利用いただきありがとうございます。</p>
"""
await sdk.adapter.mail.Send.To("user@example.com") \
    .Subject("HTML メール").Html(html_content)
```

### メールの受信

受信メールは自動的に標準 `message` イベントへ変換されます。他のメッセージと同様にリッスンできます。

```python
from ErisPulse import sdk, adapter

@adapter.on("message")
async def handle_email_messages(data: dict):
    # メッセージがメールアダプター由来か確認
    if data.get("platform") == "mail":
        sender = data.get("user_id")
        subject = data["email_raw"]["subject"]
        content = data["email_raw"]["text_content"]

        print(f"新着メール送信者: {sender}")
        print(f"件名: {subject}")
        print(f"内容:\n{content}")

        # 添付ファイルを確認
        if data.get("attachments"):
            print(f"添付ファイル: {[a['filename'] for a in data['attachments']]}")

        # 自動返信の例
        await sdk.adapter.mail.Send.To(sender) \
            .Subject(f"Re: {subject}") \
            .Text("メールを受信しました。できるだけ早く返信いたします。")
```
