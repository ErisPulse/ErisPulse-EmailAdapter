[English](platform-features.en.md) | [简体中文](platform-features.md) | [繁體中文](platform-features.zh-TW.md) | [日本語](platform-features.ja.md) | [Русский](platform-features.ru.md)

# Email Platform Features

EmailAdapter is an email adapter based on SMTP/IMAP, supporting sending, receiving and processing email.

---

## Document Info

- Module version: 4.3.2
- Maintainer: ErisPulse
- Last updated: 2026-11-10

## Overview

- Platform: general-purpose adapter sending/receiving email via standard SMTP/IMAP
- Adapter name: EmailAdapter
- Multi-account: multiple mailbox accounts can be configured simultaneously
- Connection: IMAP long-polling receive + SMTP send
- Authentication: email address + password/auth code
- OneBot12 compatibility: supports sending OneBot12-format messages

## Configuration

### Global configuration (EmailAdapter)

| Field | Type | Default | Description |
|--------|------|--------|------|
| `imap_server` | str | `imap.example.com` | Default IMAP server address |
| `imap_port` | int | `993` | Default IMAP port |
| `smtp_server` | str | `smtp.example.com` | Default SMTP server address |
| `smtp_port` | int | `465` | Default SMTP port |
| `ssl` | bool | `true` | Whether SSL is enabled by default |
| `timeout` | int | `30` | Default connection timeout (seconds) |
| `poll_interval` | int | `60` | IMAP polling interval (seconds) |
| `max_retries` | int | `3` | Maximum retries on connection failure |

### Account configuration (EmailAdapter.accounts)

Each account maps to an independent mailbox. Account-level configuration takes precedence over global configuration.

```toml
[EmailAdapter.accounts.default]
email = "user@example.com"
password = "your-password-or-auth-code"
imap_server = "imap.example.com"    # Optional; leave empty to use the global default
imap_port = 993                      # Optional
smtp_server = "smtp.example.com"    # Optional
smtp_port = 465                      # Optional
ssl = true                           # Optional
timeout = 30                         # Optional
enabled = true

[EmailAdapter.accounts.backup]
email = "backup@example.com"
password = "another-password"
enabled = true
```

## v5 paradigm updates (4.2.0)

- **Minimal Api DSL**: get_self_info (email address) / get_status / get_version / get_supported_actions
- **spawn_background task ownership**: the IMAP polling task now uses runtime.spawn_background
- **Soft framework dependency**: runtime detection of ErisPulse>=2.7.1 with a prompt; version logged at startup
- Import paths updated to Core.Bases; _load_accounts retained (global-default merging is adapter-specific logic)

## Standardization alignment (4.3.2)

Response structure and error codes follow the API response specification.

### Event and response fields

- **Message events fill the top-level `message_id`**: taken from the email `Message-ID` header
- **Email events without `Message-ID` fall back to a uuid id**: event `id` and `message_id` are no longer empty, avoiding downstream deduplication swallowing events with duplicate ids
- **`get_self_info` raw data lives at the response top level `email_raw`**; standard fields include `user_id` (email address)

### HTML sending methods

- `.Html(html: str)`: send an HTML-format email
- `.HTML(html: str)`: alias of `.Html()` (consistent with standard Send method naming)

### Error code specification

| retcode | Meaning | Description |
|---------|------|------|
| 0 | Success | — |
| 33001 | Network error | SMTP/IMAP connection failures (timeout, refused, etc.) |
| 34100 | Platform failure | SMTP rejection (recipient/sender/data/auth rejected); original error kept in `email_raw` |
| 10003 | Parameter error | Missing or invalid parameters |

### Accounts and multi-account

- `Send` reads `send_context` (event-account fallback): calling `Send` from an event context defaults to the originating account
- Multi-account sending uses `Send.Using("account_name")` to specify explicitly

---


### Implemented platform capabilities

- **Receive**: IMAP polling (body/HTML/attachments parsed into message segments), unread incremental detection
- **Send**: SMTP sending (Subject/Text/Html/Cc/Bcc/ReplyTo/Attachment), multi-account supported
- **API**: account info and run status (minimal set); concepts like email recall/groups do not apply

---

## Supported message sending types

All sending methods use chained syntax:

```python
from ErisPulse.Core import adapter
mail = adapter.get("email")

# Simple text email
await mail.Send.To("private", "to@example.com").Subject("Test").Text("Content")

# HTML email with attachment
await mail.Send.To("private", "to@example.com") \
    .Subject("HTML email") \
    .Cc(["cc1@example.com", "cc2@example.com"]) \
    .Attachment("report.pdf") \
    .Html("<h1>HTML content</h1>")

# Send a standard OB12 message via Raw_ob12
await mail.Send.To("private", "to@example.com").Raw_ob12([
    {"type": "text", "data": {"text": "Email body"}},
    {"type": "file", "data": {"file": "/path/to/attachment.pdf"}},
])

# Specify the sending account (multi-account)
await mail.Send.Using("default").To("private", "to@example.com").Text("Content")
```

> Note: with chained syntax, parameter methods (Subject / Cc / Attachment, etc.) must be called before the sending method (Text / Html / Raw_ob12).

### Basic sending methods

| Method | Description |
|------|------|
| `.Text(text: str)` | Send a plain-text email |
| `.Html(html: str)` | Send an HTML-format email (`.HTML(html)` is an alias) |
| `.MergeForward(nodes, title)` | Send a merge-forward email (body is a `<details>` collapsible HTML card; subject defaults to the title) |
| `.Raw_ob12(message, **kwargs)` | Send an OneBot12-format message |

### Chained modifier methods (return self, composable)

| Method | Description |
|------|------|
| `.Subject(subject: str)` | Set the email subject |
| `.Cc(emails: Union[str, List[str]])` | Set Cc addresses |
| `.Bcc(emails: Union[str, List[str]])` | Set Bcc addresses |
| `.ReplyTo(email: str)` | Set the Reply-To address |
| `.Attachment(file, filename: str = None)` | Add an attachment |

### OB12 segment reverse conversion (Raw_ob12)

| OB12 segment | Converted email content |
|------------|--------------|
| `text` | Plain-text body |
| `image` | Image attachment |
| `video` | Video attachment |
| `file` | File attachment |
| `audio` | Audio attachment |
| `markdown` | Converted to HTML body |

## Platform-specific event types

### Key differences

1. Email events are all of type `message`, with `detail_type` fixed to `private`
2. `user_id` is the sender's **bare email address**; `user_nickname` is the sender's display name
3. `message` segments use standard OB12 format (text + file + image segments); `disposition=attachment` parts become `file` segments, `disposition=inline` `image/*` parts become `image` segments, non-image inline parts are not converted
4. Media segment `data.file` is raw bytes, `data.name` is the filename, `data.size` is the byte count; `file` segments also keep `data.file_name` (backward compatibility); there is no platform `file_id`, bytes are fetched directly via `event.get_files()` / `event.get_file()`
5. The email subject is available via the `email_subject` extension field
6. Full raw data is kept in the `email_raw` field

### New email event (email_new)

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
        "text": "Email body content"
      }
    }
  ],
  "alt_message": "Email subject",
  "user_id": "sender@example.com",
  "user_nickname": "Saber"
}
```

### Email with attachment

`data.file` is raw bytes (shown as a placeholder below):

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "Please find the attachment"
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

### Email with inline image

`disposition=inline` `image/*` parts become `image` segments; without a filename it falls back to `inline.<subtype>`:

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "See image"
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

### Reply email event (email_reply)

When the email contains a `References` or `In-Reply-To` header, `email_raw_type` is `email_reply`:

```json
{
  "email_raw_type": "email_reply",
  "email_raw": {
    "references": "<original-msg-id@example.com>",
    "in_reply_to": "<original-msg-id@example.com>"
  }
}
```

## Extension fields

| Field | Type | Description |
|------|------|------|
| `email_raw` | dict | Full raw email data (subject/from/to/date/cc/bcc/text_content/html_content/attachments, etc.) |
| `email_raw_type` | str | Raw event type: `email_new` (new email) or `email_reply` (reply email) |
| `email_subject` | str | Email subject (convenience access) |
| `email_from` | str | Sender's bare email address (convenience access) |
| `attachments` | list | Attachment data list (includes binary `data` field, backward compatibility) |

## Standard event examples

### Full email event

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
        "text": "Please find the attachment"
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
  "alt_message": "Meeting notice",
  "user_id": "sender@example.com",
  "user_nickname": "Sender",
  "email_subject": "Meeting notice",
  "email_from": "sender@example.com",
  "email_raw": {
    "subject": "Meeting notice",
    "from": "\"Sender\" <sender@example.com>",
    "to": "<bot@example.com>",
    "date": "Wed, 9 Jul 2026 02:00:46 +0800",
    "message_id": "<abc123@example.com>",
    "references": "",
    "in_reply_to": "",
    "cc": "",
    "bcc": "",
    "text_content": "Please find the attachment",
    "html_content": "<p>Please find the attachment</p>",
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

## Sending method return value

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

## Event handling example

```python
from ErisPulse.Core.Event import message

@message.on_message()
async def handle_email(event):
    if event.get("platform") != "email":
        return
    # Sender's bare email address
    sender = event["user_id"]              # sender@example.com
    
    # Sender's display name
    nickname = event.get("user_nickname")  # Sender
    
    # Email subject
    subject = event.get("email_subject")   # Meeting notice
    
    # Plain-text body (first text segment)
    text = event.get_text()
    
    # Full raw data
    raw = event.get("email_raw", {})
    html = raw.get("html_content", "")
    
    # Handle attachments (data.file is raw bytes; also fetchable via event.get_files())
    for seg in event.get("message", []):
        if seg["type"] in ("file", "image"):
            filename = seg["data"]["name"]
            size = seg["data"]["size"]
    
    # Reply to the email
    await event.reply(f"Received: {subject}")
```
