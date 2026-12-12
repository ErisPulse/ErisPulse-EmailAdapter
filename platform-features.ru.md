[English](platform-features.en.md) | [简体中文](platform-features.md) | [繁體中文](platform-features.zh-TW.md) | [日本語](platform-features.ja.md) | [Русский](platform-features.ru.md)

# Возможности платформы Email

EmailAdapter — почтовый адаптер на базе SMTP/IMAP, поддерживающий отправку, получение и обработку писем.

---

## Информация о документе

- Версия модуля: 4.3.2
- Сопровождающий: ErisPulse
- Обновлено: 2026-11-10

## Общие сведения

- Платформа: универсальный адаптер отправки/получения почты по стандартным SMTP/IMAP
- Имя адаптера: EmailAdapter
- Несколько аккаунтов: можно одновременно настроить несколько почтовых аккаунтов
- Подключение: получение long-polling IMAP + отправка SMTP
- Аутентификация: адрес почты + пароль/код авторизации
- Совместимость с OneBot12: поддержка отправки сообщений формата OneBot12

## Конфигурация

### Глобальная конфигурация (EmailAdapter)

| Параметр | Тип | По умолчанию | Описание |
|--------|------|--------|------|
| `imap_server` | str | `imap.example.com` | Адрес IMAP-сервера по умолчанию |
| `imap_port` | int | `993` | Порт IMAP по умолчанию |
| `smtp_server` | str | `smtp.example.com` | Адрес SMTP-сервера по умолчанию |
| `smtp_port` | int | `465` | Порт SMTP по умолчанию |
| `ssl` | bool | `true` | Включён ли SSL по умолчанию |
| `timeout` | int | `30` | Таймаут соединения по умолчанию (сек) |
| `poll_interval` | int | `60` | Интервал опроса IMAP (сек) |
| `max_retries` | int | `3` | Максимум повторов при сбое соединения |

### Конфигурация аккаунтов (EmailAdapter.accounts)

Каждый аккаунт соответствует отдельному почтовому ящику. Конфигурация уровня аккаунта приоритетнее глобальной.

```toml
[EmailAdapter.accounts.default]
email = "user@example.com"
password = "your-password-or-auth-code"
imap_server = "imap.example.com"    # Необязательно; пусто — использовать глобальное значение
imap_port = 993                      # Необязательно
smtp_server = "smtp.example.com"    # Необязательно
smtp_port = 465                      # Необязательно
ssl = true                           # Необязательно
timeout = 30                         # Необязательно
enabled = true

[EmailAdapter.accounts.backup]
email = "backup@example.com"
password = "another-password"
enabled = true
```

## Обновления парадигмы v5 (4.2.0)

- **Минимальный Api DSL**: get_self_info (адрес почты) / get_status / get_version / get_supported_actions
- **Принадлежность задач spawn_background**: задача опроса IMAP теперь использует runtime.spawn_background
- **Мягкая зависимость от фреймворка**: runtime-проверка ErisPulse>=2.7.1 с подсказкой; версия логируется при запуске
- Пути импорта обновлены до Core.Bases; _load_accounts сохранён (слияние глобальных значений — специфичная логика адаптера)

## Выравнивание по стандарту (4.3.2)

Структура ответа и коды ошибок следуют спецификации ответа API.

### Поля событий и ответов

- **События сообщений заполняют `message_id` верхнего уровня**: берётся из заголовка письма `Message-ID`
- **Почтовые события без `Message-ID` откатываются к uuid**: `id` и `message_id` больше не пусты, чтобы дедупликация ниже по потоку не поглощала события с повторяющимися id
- **Исходные данные `get_self_info` находятся на верхнем уровне ответа `email_raw`**; стандартные поля включают `user_id` (адрес почты)

### Методы отправки HTML

- `.Html(html: str)`: отправить письмо в формате HTML
- `.HTML(html: str)`: псевдоним `.Html()` (согласован с именованием стандартных методов Send)

### Спецификация кодов ошибок

| retcode | Значение | Описание |
|---------|------|------|
| 0 | Успех | — |
| 33001 | Сетевая ошибка | Сбои соединения SMTP/IMAP (таймаут, отказ и т.п.) |
| 34100 | Сбой платформы | Отказ SMTP (получатель/отправитель/данные/аутентификация отклонены); исходная ошибка сохраняется в `email_raw` |
| 10003 | Ошибка параметра | Отсутствующие или недопустимые параметры |

### Аккаунты и мультиаккаунт

- `Send` читает `send_context` (резерв аккаунта события): вызов `Send` из контекста события по умолчанию возвращается к исходному аккаунту
- Мультиаккаунтная отправка явно задаётся через `Send.Using("имя_аккаунта")`

---


### Реализованные возможности платформы

- **Получение**: опрос IMAP (текст/HTML/вложения разбираются в сегменты сообщения), инкрементальное отслеживание непрочитанных
- **Отправка**: SMTP (Subject/Text/Html/Cc/Bcc/ReplyTo/Attachment), поддержка нескольких аккаунтов
- **API**: информация об аккаунте и статус работы (минимальный набор); концепции отзыва письма/групп неприменимы

---

## Поддерживаемые типы отправки сообщений

Все методы отправки используют цепочечный синтаксис:

```python
from ErisPulse.Core import adapter
mail = adapter.get("email")

# Простое текстовое письмо
await mail.Send.To("private", "to@example.com").Subject("Тест").Text("Содержимое")

# HTML-письмо с вложением
await mail.Send.To("private", "to@example.com") \
    .Subject("HTML-письмо") \
    .Cc(["cc1@example.com", "cc2@example.com"]) \
    .Attachment("report.pdf") \
    .Html("<h1>HTML-содержимое</h1>")

# Отправка стандартного сообщения OB12 через Raw_ob12
await mail.Send.To("private", "to@example.com").Raw_ob12([
    {"type": "text", "data": {"text": "Тело письма"}},
    {"type": "file", "data": {"file": "/path/to/attachment.pdf"}},
])

# Указание аккаунта отправки (мультиаккаунт)
await mail.Send.Using("default").To("private", "to@example.com").Text("Содержимое")
```

> Примечание: при цепочечном синтаксисе методы параметров (Subject / Cc / Attachment и т.д.) должны вызываться до метода отправки (Text / Html / Raw_ob12).

### Базовые методы отправки

| Метод | Описание |
|------|------|
| `.Text(text: str)` | Отправить письмо в обычном тексте |
| `.Html(html: str)` | Отправить письмо в формате HTML (`.HTML(html)` — псевдоним) |
| `.MergeForward(nodes, title)` | Отправить письмо сводной пересылки (тело — сворачиваемая HTML-карточка `<details>`; тема по умолчанию берётся из заголовка) |
| `.Raw_ob12(message, **kwargs)` | Отправить сообщение формата OneBot12 |

### Цепочечные методы-модификаторы (возвращают self, комбинируются)

| Метод | Описание |
|------|------|
| `.Subject(subject: str)` | Задать тему письма |
| `.Cc(emails: Union[str, List[str]])` | Задать адреса Cc |
| `.Bcc(emails: Union[str, List[str]])` | Задать адреса Bcc |
| `.ReplyTo(email: str)` | Задать адрес Reply-To |
| `.Attachment(file, filename: str = None)` | Добавить вложение |

### Обратное преобразование сегментов OB12 (Raw_ob12)

| Сегмент OB12 | Преобразуемое содержимое письма |
|------------|--------------|
| `text` | Текстовое тело |
| `image` | Вложение-изображение |
| `video` | Вложение-видео |
| `file` | Вложение-файл |
| `audio` | Вложение-аудио |
| `markdown` | Преобразуется в HTML-тело |

## Специфичные типы событий платформы

### Ключевые отличия

1. Почтовые события всегда типа `message`, `detail_type` фиксирован как `private`
2. `user_id` — **чистый адрес почты** отправителя; `user_nickname` — отображаемое имя отправителя
3. Сегменты `message` в стандартном формате OB12 (text + file + image); части `disposition=attachment` становятся сегментами `file`, части `disposition=inline` `image/*` — сегментами `image`, не-image inline-части не преобразуются
4. В медиа-сегментах `data.file` — исходные bytes, `data.name` — имя файла, `data.size` — число байт; сегменты `file` также сохраняют `data.file_name` (обратная совместимость); платформенного `file_id` нет, байты берутся напрямую через `event.get_files()` / `event.get_file()`
5. Тема письма доступна через поле расширения `email_subject`
6. Полные исходные данные сохраняются в поле `email_raw`

### Событие нового письма (email_new)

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
        "text": "Содержимое тела письма"
      }
    }
  ],
  "alt_message": "Тема письма",
  "user_id": "sender@example.com",
  "user_nickname": "Saber"
}
```

### Письмо с вложением

`data.file` — исходные bytes (ниже показаны заполнителем):

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "См. вложение"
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

### Письмо со встроенным изображением

Части `disposition=inline` `image/*` становятся сегментами `image`; без имени файла откат к `inline.<подтип>`:

```json
{
  "message": [
    {
      "type": "text",
      "data": {
        "text": "См. изображение"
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

### Событие письма-ответа (email_reply)

Если письмо содержит заголовок `References` или `In-Reply-To`, `email_raw_type` равен `email_reply`:

```json
{
  "email_raw_type": "email_reply",
  "email_raw": {
    "references": "<original-msg-id@example.com>",
    "in_reply_to": "<original-msg-id@example.com>"
  }
}
```

## Поля расширения

| Поле | Тип | Описание |
|------|------|------|
| `email_raw` | dict | Полные исходные данные письма (subject/from/to/date/cc/bcc/text_content/html_content/attachments и т.д.) |
| `email_raw_type` | str | Исходный тип события: `email_new` (новое письмо) или `email_reply` (письмо-ответ) |
| `email_subject` | str | Тема письма (удобный доступ) |
| `email_from` | str | Чистый адрес почты отправителя (удобный доступ) |
| `attachments` | list | Список данных вложений (с бинарным полем `data`, обратная совместимость) |

## Примеры стандартных событий

### Полное событие письма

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
        "text": "См. вложение"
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
  "alt_message": "Уведомление о собрании",
  "user_id": "sender@example.com",
  "user_nickname": "Sender",
  "email_subject": "Уведомление о собрании",
  "email_from": "sender@example.com",
  "email_raw": {
    "subject": "Уведомление о собрании",
    "from": "\"Sender\" <sender@example.com>",
    "to": "<bot@example.com>",
    "date": "Wed, 9 Jul 2026 02:00:46 +0800",
    "message_id": "<abc123@example.com>",
    "references": "",
    "in_reply_to": "",
    "cc": "",
    "bcc": "",
    "text_content": "См. вложение",
    "html_content": "<p>См. вложение</p>",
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

## Возвращаемое значение метода отправки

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

## Пример обработки события

```python
from ErisPulse.Core.Event import message

@message.on_message()
async def handle_email(event):
    if event.get("platform") != "email":
        return
    # Чистый адрес почты отправителя
    sender = event["user_id"]              # sender@example.com
    
    # Отображаемое имя отправителя
    nickname = event.get("user_nickname")  # Sender
    
    # Тема письма
    subject = event.get("email_subject")   # Уведомление о собрании
    
    # Текстовое тело (первый сегмент text)
    text = event.get_text()
    
    # Полные исходные данные
    raw = event.get("email_raw", {})
    html = raw.get("html_content", "")
    
    # Обработка вложений (data.file — исходные bytes; также доступно через event.get_files())
    for seg in event.get("message", []):
        if seg["type"] in ("file", "image"):
            filename = seg["data"]["name"]
            size = seg["data"]["size"]
    
    # Ответ на письмо
    await event.reply(f"Получено: {subject}")
```
