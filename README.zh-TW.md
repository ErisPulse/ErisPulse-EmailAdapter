[English](README.md) | [簡體中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [Русский](README.ru.md)

<div align="center">

<img src="https://raw.githubusercontent.com/ErisPulse/ErisPulse/main/.github/assets/ErisPulseLogo.png" width="180" alt="ErisPulse-EmailAdapter" />

# ErisPulse-EmailAdapter

**ErisPulse 郵箱適配器 — 把任意郵箱變成機器人**

<p>
  <a href="https://github.com/ErisPulse/ErisPulse/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License"></a>
  <img src="https://raw.githubusercontent.com/ErisPulse/.github/main/assets/badges/adapter.svg" alt="ErisPulse">
</p>

</div>

---

ErisPulse 框架的郵箱適配器，在 ErisPulse 生態中以事件形式收發電子郵件。

## 功能特性

- **多帳戶支持**：可配置多個郵箱帳戶，每個帳戶可設置獨立的SMTP/IMAP參數
- **全局配置**：可定義全局SMTP和IMAP設置，所有帳戶均可繼承
- **郵件輪詢**：自動檢查郵箱帳戶中的新郵件(未讀郵件)，並將其轉換為標準ErisPulse事件
- **DSL發送**：使用標準ErisPulse `Send` DSL輕鬆發送郵件
- **附件支持**：支持發送和接收郵件附件
- **HTML與純文字**：同時支持HTML和純文字郵件內容

## 安裝

像安裝其他ErisPulse模塊或適配器一樣安裝本適配器：

```bash
epsdk install Email
```

如果與ErisPulse安裝在同一個Python環境中，它將被自動發現。

## 配置

首次運行後，適配器會在您的`config.toml`文件中生成預設配置塊。您需要用真實的郵箱帳戶訊息更新它。

### 配置示例

```toml
[EmailAdapter.global]
imap_server = "imap.example.com"  # 全局IMAP伺服器
imap_port = 993                   # IMAP埠
smtp_server = "smtp.example.com"  # 全局SMTP伺服器
smtp_port = 465                   # SMTP埠
ssl = true                        # 使用SSL/TLS加密
timeout = 30                      # 連線超時時間(秒)
poll_interval = 10                # 郵件輪詢間隔(秒)
max_retries = 3                   # 失敗連線的最大重試次數

[EmailAdapter.accounts."support@example.com"]
email = "support@example.com"     # 帳戶郵箱地址
password = "yourpassword"         # 帳戶密碼

[EmailAdapter.accounts."user@example.com"]
email = "user@example.com"
password = "anotherpassword"
```

## 使用方法

### 發送郵件

使用標準ErisPulse `Send` DSL發送郵件。接收者應為目標郵箱地址。

```python
from ErisPulse import sdk

# 從預設帳戶發送
await sdk.adapter.mail.Send.To("recipient@example.com").Text("來自ErisPulse的問候！")

# 從特定帳戶發送帶主題的郵件
await sdk.adapter.mail.Send.Using("support@example.com").To("client@company.com") \
    .Subject("重要更新") \
    .Attachment("document.pdf") \
    .Text("請查看附件中的文件。")


# 發送HTML郵件
html_content = """
<h1>歡迎！</h1>
<p>感謝使用我們的服務。</p>
"""
await sdk.adapter.mail.Send.To("user@example.com") \
    .Subject("HTML郵件").Html(html_content)
```

### 接收郵件

收到的郵件會自動轉換為標準`message`事件。您可以像監聽其他訊息一樣監聽它們。

```python
from ErisPulse import sdk, adapter

@adapter.on("message")
async def handle_email_messages(data: dict):
    # 檢查訊息是否來自郵箱適配器
    if data.get("platform") == "mail":
        sender = data.get("user_id")
        subject = data["email_raw"]["subject"]
        content = data["email_raw"]["text_content"]
        
        print(f"新郵件來自: {sender}")
        print(f"主題: {subject}")
        print(f"內容:\n{content}")
        
        # 檢查附件
        if data.get("attachments"):
            print(f"附件: {[a['filename'] for a in data['attachments']]}")

        # 自動回覆示例
        await sdk.adapter.mail.Send.To(sender) \
            .Subject(f"回覆: {subject}") \
            .Text("已收到您的郵件，我們將儘快回覆。")
```
