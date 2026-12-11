"""入站 MIME 附件/inline 图片成段契约（离线 MIME 桩，无真实网络/凭据）。"""

from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from types import SimpleNamespace
from typing import ClassVar

from EmailAdapter.Core import EmailAdapter

_PDF_BYTES = b"%PDF-1.4 stub payload"
_PNG_BYTES = b"\x89PNG\r\n\x1a\n stub image bytes"


class _HarnessAdapter(EmailAdapter):
    """绕过框架配置加载的测试适配器。"""

    accounts: ClassVar[dict] = {
        "default": SimpleNamespace(email="bot@example.invalid")
    }

    def __init__(self):
        pass


def _convert(msg):
    return _HarnessAdapter()._convert_email_to_event(msg, "default")


def _set_disposition(part, disposition, filename=None):
    del part["Content-Disposition"]
    if filename is not None:
        part.add_header("Content-Disposition", disposition, filename=filename)
    else:
        part.add_header("Content-Disposition", disposition)


def _mixed_mail_with_attachment():
    msg = MIMEMultipart("mixed")
    msg["Subject"] = "带附件"
    msg["From"] = "Sender <sender@example.invalid>"
    msg["To"] = "bot@example.invalid"
    msg.attach(MIMEText("请查收附件", "plain", "utf-8"))
    part = MIMEApplication(_PDF_BYTES, _subtype="pdf")
    _set_disposition(part, "attachment", filename="doc.pdf")
    msg.attach(part)
    return msg


class TestAttachmentSegment:
    def test_attachment_segment_carries_bytes_and_name(self):
        event = _convert(_mixed_mail_with_attachment())
        file_segs = [s for s in event["message"] if s["type"] == "file"]
        assert len(file_segs) == 1
        data = file_segs[0]["data"]
        assert data["file"] == _PDF_BYTES
        assert isinstance(data["file"], bytes)
        assert data["name"] == "doc.pdf"
        assert data["size"] == len(_PDF_BYTES)
        assert "file_id" not in data

    def test_top_level_attachments_kept_for_compat(self):
        event = _convert(_mixed_mail_with_attachment())
        assert event["attachments"][0]["data"] == _PDF_BYTES
        assert event["attachments"][0]["filename"] == "doc.pdf"
        assert event["email_raw"]["attachments"] == ["doc.pdf"]

    def test_encoded_filename_decoded(self):
        msg = MIMEMultipart("mixed")
        msg["Subject"] = "编码文件名"
        msg["From"] = "sender@example.invalid"
        msg["To"] = "bot@example.invalid"
        msg.attach(MIMEText("正文", "plain", "utf-8"))
        part = MIMEApplication(_PDF_BYTES, _subtype="pdf")
        _set_disposition(part, "attachment", filename=("utf-8", "", "报告.pdf"))
        msg.attach(part)
        event = _convert(msg)
        file_segs = [s for s in event["message"] if s["type"] == "file"]
        assert file_segs[0]["data"]["name"] == "报告.pdf"


class TestInlineImageSegment:
    def _related_mail(self, image_filename="logo.png"):
        msg = MIMEMultipart("related")
        msg["Subject"] = "内嵌图片"
        msg["From"] = "sender@example.invalid"
        msg["To"] = "bot@example.invalid"
        msg.attach(MIMEText("<p>见图</p>", "html", "utf-8"))
        img = MIMEImage(_PNG_BYTES, _subtype="png")
        _set_disposition(img, "inline", filename=image_filename)
        msg.attach(img)
        return msg

    def test_inline_image_becomes_image_segment(self):
        event = _convert(self._related_mail())
        image_segs = [s for s in event["message"] if s["type"] == "image"]
        assert len(image_segs) == 1
        data = image_segs[0]["data"]
        assert data["file"] == _PNG_BYTES
        assert isinstance(data["file"], bytes)
        assert data["name"] == "logo.png"
        assert data["size"] == len(_PNG_BYTES)
        assert "file_id" not in data

    def test_inline_image_without_filename_gets_fallback_name(self):
        event = _convert(self._related_mail(image_filename=None))
        image_segs = [s for s in event["message"] if s["type"] == "image"]
        assert len(image_segs) == 1
        assert image_segs[0]["data"]["name"]

    def test_non_image_inline_not_converted(self):
        msg = self._related_mail()
        part = MIMEApplication(b"inline binary", _subtype="octet-stream")
        _set_disposition(part, "inline", filename="note.bin")
        msg.attach(part)
        event = _convert(msg)
        types = [s["type"] for s in event["message"]]
        assert types.count("image") == 1
        assert "file" not in types
        assert all(
            s["data"].get("name") != "note.bin" for s in event["message"]
        )


class TestPlainMailUnaffected:
    def test_text_only_mail_has_single_text_segment(self):
        msg = MIMEText("普通正文", "plain", "utf-8")
        msg["Subject"] = "无附件"
        msg["From"] = "sender@example.invalid"
        msg["To"] = "bot@example.invalid"
        event = _convert(msg)
        assert event["message"] == [
            {"type": "text", "data": {"text": "普通正文"}}
        ]
        assert event["attachments"] == []