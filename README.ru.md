[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | [日本語](README.ja.md) | [Русский](README.ru.md)

<div align="center">

<img src="https://raw.githubusercontent.com/ErisPulse/ErisPulse/main/.github/assets/ErisPulseLogo.png" width="180" alt="ErisPulse-EmailAdapter" />

# ErisPulse-EmailAdapter

**Адаптер ErisPulse Email — любой почтовый ящик как бот**

<p>
  <a href="https://github.com/ErisPulse/ErisPulse/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License"></a>
  <img src="https://raw.githubusercontent.com/ErisPulse/.github/main/assets/badges/adapter.svg" alt="ErisPulse">
</p>

</div>

---

Почтовый адаптер для фреймворка ErisPulse. Отправляет и получает письма как события в экосистеме ErisPulse.

## Возможности

- **Поддержка нескольких аккаунтов**: настройка нескольких почтовых аккаунтов с независимыми параметрами SMTP/IMAP
- **Глобальная конфигурация**: общие параметры SMTP и IMAP, наследуемые всеми аккаунтами
- **Опрос почты**: автоматическая проверка новых писем (непрочитанных) и преобразование в стандартные события ErisPulse
- **Отправка через DSL**: отправка писем через стандартный `Send` DSL ErisPulse
- **Вложения**: поддержка отправки и получения вложений
- **HTML и обычный текст**: поддержка обоих форматов содержимого

## Установка

Установите адаптер как любой другой модуль или адаптер ErisPulse:

```bash
epsdk install Email
```

При установке в то же окружение Python, что и ErisPulse, он обнаруживается автоматически.

## Настройка

После первого запуска адаптер создаёт блок конфигурации по умолчанию в `config.toml`. Обновите его реальными учётными данными почтового аккаунта.

### Пример конфигурации

```toml
[EmailAdapter.global]
imap_server = "imap.example.com"  # Глобальный IMAP-сервер
imap_port = 993                   # Порт IMAP
smtp_server = "smtp.example.com"  # Глобальный SMTP-сервер
smtp_port = 465                   # Порт SMTP
ssl = true                        # Использовать шифрование SSL/TLS
timeout = 30                      # Таймаут соединения (сек)
poll_interval = 10                # Интервал опроса почты (сек)
max_retries = 3                   # Максимум повторов при сбое соединения

[EmailAdapter.accounts."support@example.com"]
email = "support@example.com"     # Адрес почты аккаунта
password = "yourpassword"         # Пароль аккаунта

[EmailAdapter.accounts."user@example.com"]
email = "user@example.com"
password = "anotherpassword"
```

## Использование

### Отправка писем

Отправляйте письма через стандартный `Send` DSL ErisPulse. Получатель — целевой адрес почты.

```python
from ErisPulse import sdk

# Отправка с аккаунта по умолчанию
await sdk.adapter.mail.Send.To("recipient@example.com").Text("Привет от ErisPulse!")

# Отправка письма с темой с указанного аккаунта
await sdk.adapter.mail.Send.Using("support@example.com").To("client@company.com") \
    .Subject("Важное обновление") \
    .Attachment("document.pdf") \
    .Text("Пожалуйста, ознакомьтесь с документом во вложении.")

# Отправка HTML-письма
html_content = """
<h1>Добро пожаловать!</h1>
<p>Спасибо за использование нашего сервиса.</p>
"""
await sdk.adapter.mail.Send.To("user@example.com") \
    .Subject("HTML-письмо").Html(html_content)
```

### Получение писем

Полученные письма автоматически преобразуются в стандартные события `message`. Их можно слушать как любые другие сообщения.

```python
from ErisPulse import sdk, adapter

@adapter.on("message")
async def handle_email_messages(data: dict):
    # Проверка, что сообщение от почтового адаптера
    if data.get("platform") == "mail":
        sender = data.get("user_id")
        subject = data["email_raw"]["subject"]
        content = data["email_raw"]["text_content"]

        print(f"Новое письмо от: {sender}")
        print(f"Тема: {subject}")
        print(f"Содержимое:\n{content}")

        # Проверка вложений
        if data.get("attachments"):
            print(f"Вложения: {[a['filename'] for a in data['attachments']]}")

        # Пример автоответа
        await sdk.adapter.mail.Send.To(sender) \
            .Subject(f"Re: {subject}") \
            .Text("Ваше письмо получено. Мы ответим как можно скорее.")
```
