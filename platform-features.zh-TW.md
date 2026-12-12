[English](platform-features.en.md) | [简体中文](platform-features.md) | [繁體中文](platform-features.zh-TW.md) | [日本語](platform-features.ja.md) | [Русский](platform-features.ru.md)

# 郵件平台特性文件

EmailAdapter 是基於 SMTP/IMAP 協議的郵件適配器，支持郵件發送、接收和處理。

---

## 文件訊息

- 對應模塊版本: 4.3.2
- 維護者: ErisPulse
- 最後更新: 2026-11-10

## 基本資訊

- 平台簡介：通過標準 SMTP/IMAP 協議收發郵件的通用適配器
- 適配器名稱：EmailAdapter
- 多帳戶支持：支持同時配置多個郵箱帳戶
- 連線方式：IMAP 長輪詢接收 + SMTP 發送
- 認證方式：郵箱地址 + 密碼/授權碼
- OneBot12 相容：支持發送 OneBot12 格式訊息

## 配置說明

### 全局配置（EmailAdapter）

| 配置項 | 類型 | 預設值 | 說明 |
|--------|------|--------|------|
| `imap_server` | str | `imap.example.com` | 預設 IMAP 伺服器地址 |
| `imap_port` | int | `993` | 預設 IMAP 埠 |
| `smtp_server` | str | `smtp.example.com` | 預設 SMTP 伺服器地址 |
| `smtp_port` | int | `465` | 預設 SMTP 埠 |
| `ssl` | bool | `true` | 是否預設啟用 SSL |
| `timeout` | int | `30` | 預設連線超時（秒） |
| `poll_interval` | int | `60` | IMAP 輪詢間隔（秒） |
| `max_retries` | int | `3` | 連線失敗最大重試次數 |

### 帳戶配置（EmailAdapter.accounts）

每個帳戶對應一個獨立郵箱。帳戶級配置優先於全局配置。

```toml
[EmailAdapter.accounts.default]
email = "user@example.com"
password = "your-password-or-auth-code"
imap_server = "imap.example.com"    # 可選，留空使用全局預設
imap_port = 993                      # 可選
smtp_server = "smtp.example.com"    # 可選
smtp_port = 465                      # 可選
ssl = true                           # 可選
timeout = 30                         # 可選
enabled = true

[EmailAdapter.accounts.backup]
email = "backup@example.com"
password = "another-password"
enabled = true
```

## v5 範式更新（4.2.0）

- **Api DSL 最小集**：get_self_info（郵箱地址）/get_status/get_version/get_supported_actions
- **spawn_background 任務歸屬**：IMAP 輪詢任務改用 runtime.spawn_background
- **框架軟依賴**：運行時檢測 ErisPulse>=2.7.1 並提示；啟動輸出版本日誌
- 導入路徑更新至 Core.Bases；_load_accounts 保留（全局預設值合併為該適配器特有邏輯）

## 標準化對齊（4.3.2）

響應結構與錯誤碼遵循 API 響應規範。

### 事件與響應欄位

- **訊息事件補齊頂層 `message_id`**：取郵件 `Message-ID` 頭
- **無 `Message-ID` 的郵件事件 id 回退 uuid**：事件 `id` 與 `message_id` 不再為空，避免事件因 id 重複被下遊去重吞掉
- **`get_self_info` 原始資料位於響應頂層 `email_raw`**，標準欄位含 `user_id`（郵箱地址）

### HTML 發送方法

- `.Html(html: str)`：發送 HTML 格式郵件
- `.HTML(html: str)`：`.Html()` 的別名（與標準 Send 方法命名保持一致）

### 錯誤碼規範

| retcode | 含義 | 說明 |
|---------|------|------|
| 0 | 成功 | — |
| 33001 | 網路錯誤 | SMTP/IMAP 連線類失敗（超時、拒連等） |
| 34100 | 平台失敗 | SMTP 拒絕（收件人/發件人/資料/認證被拒）；原始錯誤保留在 `email_raw` |
| 10003 | 參數錯誤 | 缺少或無效參數 |

### 帳戶與多帳戶

- `Send` 讀取 `send_context`（事件帳戶兜底）：從事件上下文調用 `Send` 時預設回落到來源帳戶
- 多帳戶發送用 `Send.Using("帳戶名")` 顯式指定

---


### 已對接平台能力

- **接收**：IMAP 輪詢收信（正文/HTML/附件解析為訊息段），未讀增量檢測
- **發送**：SMTP 發信（Subject/Text/Html/Cc/Bcc/ReplyTo/Attachment），支持多帳戶
- **API**：帳戶訊息與運行狀態（最小集）；郵件撤回/群組等概念不適用

---

## 支持的訊息發送類型

所有發送方法均通過鏈式語法實現：

```python
from ErisPulse.Core import adapter
mail = adapter.get("email")

# 簡單文字郵件
await mail.Send.To("private", "to@example.com").Subject("測試").Text("內容")

# 帶附件的 HTML 郵件
await mail.Send.To("private", "to@example.com") \
    .Subject("HTML郵件") \
    .Cc(["cc1@example.com", "cc2@example.com"]) \
    .Attachment("report.pdf") \
    .Html("<h1>HTML內容</h1>")

# 使用 Raw_ob12 發送標準 OB12 訊息
await mail.Send.To("private", "to@example.com").Raw_ob12([
    {"type": "text", "data": {"text": "郵件正文"}},
    {"type": "file", "data": {"file": "/path/to/attachment.pdf"}},
])

# 指定發送帳戶（多帳戶）
await mail.Send.Using("default").To("private", "to@example.com").Text("內容")
```

> 注意：使用鏈式語法時，參數方法（Subject / Cc / Attachment 等）必須在發送方法（Text / Html / Raw_ob12）之前調用。

### 基礎發送方法

| 方法 | 說明 |
|------|------|
| `.Text(text: str)` | 發送純文字郵件 |
| `.Html(html: str)` | 發送 HTML 格式郵件（`.HTML(html)` 為別名） |
| `.MergeForward(nodes, title)` | 發送合併轉發郵件（正文為 `<details>` 摺疊 HTML 卡片，主題預設取標題） |
| `.Raw_ob12(message, **kwargs)` | 發送 OneBot12 格式訊息 |

### 鏈式修飾方法（返回 self，可組合使用）

| 方法 | 說明 |
|------|------|
| `.Subject(subject: str)` | 設置郵件主題 |
| `.Cc(emails: Union[str, List[str]])` | 設置抄送地址 |
| `.Bcc(emails: Union[str, List[str]])` | 設置密送地址 |
| `.ReplyTo(email: str)` | 設置回覆地址 |
| `.Attachment(file, filename: str = None)` | 添加附件 |

### OB12 訊息段反向轉換（Raw_ob12）

| OB12 訊息段 | 轉換為郵件內容 |
|------------|--------------|
| `text` | 純文字正文 |
| `image` | 圖片附件 |
| `video` | 視頻附件 |
| `file` | 文件附件 |
| `audio` | 音頻附件 |
| `markdown` | 轉為 HTML 正文 |

## 特有事件類型

### 核心差異點

1. 郵件事件均為 `message` 類型，`detail_type` 固定為 `private`
2. `user_id` 為發件人**純郵箱地址**，`user_nickname` 為發件人顯示名
3. `message` 訊息段為標準 OB12 格式（text 段 + file 段 + image 段）；`disposition=attachment` 部件轉 `file` 段，`disposition=inline` 的 `image/*` 部件轉 `image` 段，非圖片 inline 部件不轉段
4. 媒體段 `data.file` 為原始 bytes，`data.name` 為文件名，`data.size` 為字節數；`file` 段另保留 `data.file_name`（向後相容）；無平台 `file_id`，字節經 `event.get_files()` / `event.get_file()` 直取
5. 郵件主題通過 `email_subject` 擴展欄位獲取
6. 完整原始資料保留在 `email_raw` 欄位中

### 新郵件事件（email_new）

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
        "text": "郵件正文內容"
      }
    }
  ],
  "alt_message": "郵件主題",
  "user_id": "sender@example.com",
  "user_nickname": "Saber"
}
```

### 帶附件的郵件

`data.file` 為原始 bytes（下例以佔位符表示）：

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "請查收附件"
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

### 內嵌圖片的郵件

`disposition=inline` 的 `image/*` 部件轉 `image` 段；無文件名時回退為 `inline.<子類型>`：

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "見圖"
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

### 回覆郵件事件（email_reply）

當郵件包含 `References` 或 `In-Reply-To` 頭時，`email_raw_type` 為 `email_reply`：

```json
{
  "email_raw_type": "email_reply",
  "email_raw": {
    "references": "<original-msg-id@example.com>",
    "in_reply_to": "<original-msg-id@example.com>"
  }
}
```

## 擴展欄位說明

| 欄位 | 類型 | 說明 |
|------|------|------|
| `email_raw` | dict | 完整原始郵件資料（subject/from/to/date/cc/bcc/text_content/html_content/attachments 等） |
| `email_raw_type` | str | 原始事件類型：`email_new`（新郵件）或 `email_reply`（回覆郵件） |
| `email_subject` | str | 郵件主題（便捷訪問） |
| `email_from` | str | 發件人純郵箱地址（便捷訪問） |
| `attachments` | list | 附件資料列表（含二進位 `data` 欄位，向後相容） |

## 標準事件示例

### 完整郵件事件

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
        "text": "請查收附件"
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
  "alt_message": "會議通知",
  "user_id": "sender@example.com",
  "user_nickname": "Sender",
  "email_subject": "會議通知",
  "email_from": "sender@example.com",
  "email_raw": {
    "subject": "會議通知",
    "from": "\"Sender\" <sender@example.com>",
    "to": "<bot@example.com>",
    "date": "Wed, 9 Jul 2026 02:00:46 +0800",
    "message_id": "<abc123@example.com>",
    "references": "",
    "in_reply_to": "",
    "cc": "",
    "bcc": "",
    "text_content": "請查收附件",
    "html_content": "<p>請查收附件</p>",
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

## 發送方法返回值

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

## 事件處理示例

```python
from ErisPulse.Core.Event import message

@message.on_message()
async def handle_email(event):
    if event.get("platform") != "email":
        return
    # 發件人純郵箱地址
    sender = event["user_id"]              # sender@example.com
    
    # 發件人顯示名
    nickname = event.get("user_nickname")  # Sender
    
    # 郵件主題
    subject = event.get("email_subject")   # 會議通知
    
    # 純文字正文（第一個 text 段）
    text = event.get_text()
    
    # 完整原始資料
    raw = event.get("email_raw", {})
    html = raw.get("html_content", "")
    
    # 處理附件（data.file 為原始 bytes；也可經 event.get_files() 直取）
    for seg in event.get("message", []):
        if seg["type"] in ("file", "image"):
            filename = seg["data"]["name"]
            size = seg["data"]["size"]
    
    # 回覆郵件
    await event.reply(f"已收到：{subject}")
```
