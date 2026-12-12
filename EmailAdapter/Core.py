import asyncio
import base64
import email
import html as _html
import imaplib
import logging
import mimetypes
import re
import smtplib
import ssl
import time
import uuid
from dataclasses import dataclass, field
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import BinaryIO, Dict, List, Optional, Union
from urllib.parse import unquote, urlparse

from ErisPulse.Core import adapter as adapter_mgr
from ErisPulse.Core import client
from ErisPulse.Core.Bases.adapter import BaseAdapter
from ErisPulse.Core.Bases import BaseConfig, BotAccountConfig
from ErisPulse.Core.Bases.config_schema import dict_to_dataclass
from ErisPulse.Core.config import config as config_mgr
from ErisPulse.Core.Event import unregister_platform_event_methods
from ErisPulse.Core.i18n import i18n

try:
    from ErisPulse.runtime.tasks import spawn_background
except ImportError:  # pragma: no cover
    spawn_background = None

__version__ = "4.3.6"

# 软依赖的框架最低版本（运行时检测，仅提示不强制）
MIN_FRAMEWORK_VERSION = (2, 7, 1)


def _forward_node_text(node: Dict) -> str:
    """提取合并转发节点 content 中全部 text 段文本（段间直接连接）"""
    data = node.get("data") or {}
    return "".join(
        str(seg.get("data", {}).get("text") or "")
        for seg in (data.get("content") or [])
        if isinstance(seg, dict) and seg.get("type") == "text"
    )


def _forward_nodes_plain(nodes, separator: str = "\n") -> str:
    """合并转发节点降级纯文本：每条「昵称: 正文」"""
    lines = []
    for node in nodes if isinstance(nodes, list) else [nodes]:
        if not isinstance(node, dict):
            continue
        data = node.get("data") or {}
        nickname = str(data.get("nickname") or "").strip()
        text = _forward_node_text(node).strip()
        if nickname and text:
            lines.append(f"{nickname}: {text}")
        elif text:
            lines.append(text)
    return separator.join(lines)


def _build_forward_html(nodes, title: str = "合并聊天记录") -> str:
    """渲染合并转发折叠 HTML 卡片（<details> 折叠 + CSS 系统色，自动适配明暗主题）"""
    bubbles = []
    for node in nodes if isinstance(nodes, list) else [nodes]:
        if not isinstance(node, dict):
            continue
        data = node.get("data") or {}
        nickname = str(data.get("nickname") or "")
        text = _forward_node_text(node).strip()
        if not text:
            continue
        body = _html.escape(text).replace("\n", "<br>")
        bubbles.append(
            '<div style="margin:8px 0;padding:10px 12px;border:1px solid GrayText;border-radius:8px;'
            'background:Canvas;color:CanvasText;">'
            '<div style="font-size:12px;line-height:1.4;margin-bottom:6px;color:GrayText;">'
            f"<strong>{_html.escape(nickname)}</strong></div>"
            '<div style="font-size:14px;line-height:1.6;word-break:break-word;color:CanvasText;">' + body + "</div></div>"
        )
    if not bubbles:
        return ""
    return (
        '<div style="color:CanvasText;color-scheme:light dark;">'
        '<details style="width:100%;box-sizing:border-box;border:1px solid GrayText;border-radius:10px;'
        'background:Canvas;color:CanvasText;overflow:hidden;">'
        '<summary style="list-style:none;cursor:pointer;padding:10px 12px;background:Canvas;'
        'border-bottom:1px solid GrayText;font-size:14px;font-weight:600;color:CanvasText;">'
        f"{_html.escape(title)}</summary>"
        '<div style="padding:8px 10px;">' + "".join(bubbles) + "</div></details></div>"
    )


def _wrap_email_html(body: str) -> str:
    """包装为完整 HTML 文档（声明 charset，避免邮件客户端乱码）"""
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "</head><body>" + body + "</body></html>"
    )


def _strip_file_scheme(path: str) -> str:
    """剥除 file:// 前缀并解码百分号编码（file:///D:/a%20b.png → D:/a b.png）"""
    if path.startswith("file://"):
        path = unquote(path[len("file://"):])
        if re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
    return path


def _decode_bare_base64(text: str) -> Optional[bytes]:
    """裸 base64 字符串解码，非法格式返回 None"""
    text = text.strip()
    if not text or len(text) % 4 != 0:
        return None
    if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", text):
        return None
    try:
        return base64.b64decode(text, validate=True)
    except Exception:
        return None


def _decode_data_uri(uri: str) -> tuple:
    """data: URI 解码为 (bytes, 失败原因)；;base64 载荷按 base64 解码，其余按 URL 编码文本解码"""
    header, sep, payload = uri.partition(",")
    if not sep:
        return None, "data URI 缺少 , 分隔符"
    if ";base64" in header:
        try:
            return base64.b64decode(payload.strip()), None
        except Exception as e:
            return None, f"data URI base64 解码失败: {e}"
    return unquote(payload).encode("utf-8"), None


def _detect_mime_from_magic(data: bytes) -> str:
    """按文件头魔数探测 MIME 类型，未识别返回空字符串"""
    if not data or len(data) < 12:
        return ""
    h = data[:16]
    if h[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if h[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if h[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return "image/webp"
    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        return "audio/wav"
    if h[4:8] == b"ftyp":
        return "video/mp4"
    if h[:3] == b"ID3" or h[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if h[:4] == b"OggS":
        return "audio/ogg"
    if h[:4] == b"%PDF-":
        return "application/pdf"
    if h[:4] == b"PK\x03\x04":
        return "application/zip"
    return ""


_MIME_EXT_FALLBACK = {
    "image/jpeg": ".jpg",
    "audio/wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "video/mp4": ".mp4",
}


def _default_attachment_filename(data: bytes) -> str:
    """无文件名附件的默认名：attachment + 按魔数/mimetypes 推测的扩展名，探测不出用 bin"""
    mime = _detect_mime_from_magic(data)
    ext = ""
    if mime:
        ext = mimetypes.guess_extension(mime) or _MIME_EXT_FALLBACK.get(mime, "")
    if not ext:
        return "attachment.bin"
    return "attachment" + (ext if ext.startswith(".") else "." + ext)


@dataclass
class EmailGlobalConfig(BaseConfig):
    """Email 适配器全局配置（适用于所有账户的默认值）"""

    imap_server: str = field(
        default="imap.example.com",
        metadata={
            "description": {"i18n": "email.imap_server", "default": "默认 IMAP 服务器地址"},
            "ui": {"widget": "text", "group": "imap", "order": 1},
        },
    )
    imap_port: int = field(
        default=993,
        metadata={
            "description": {"i18n": "email.imap_port", "default": "默认 IMAP 端口"},
            "ui": {"widget": "number", "group": "imap", "order": 2},
        },
    )
    smtp_server: str = field(
        default="smtp.example.com",
        metadata={
            "description": {"i18n": "email.smtp_server", "default": "默认 SMTP 服务器地址"},
            "ui": {"widget": "text", "group": "smtp", "order": 3},
        },
    )
    smtp_port: int = field(
        default=465,
        metadata={
            "description": {"i18n": "email.smtp_port", "default": "默认 SMTP 端口"},
            "ui": {"widget": "number", "group": "smtp", "order": 4},
        },
    )
    ssl: bool = field(
        default=True,
        metadata={
            "description": {"i18n": "email.ssl", "default": "是否默认启用 SSL"},
            "ui": {"widget": "switch", "group": "basic", "order": 5},
        },
    )
    timeout: int = field(
        default=30,
        metadata={
            "description": {"i18n": "email.timeout", "default": "默认连接超时（秒）"},
            "ui": {"widget": "number", "group": "basic", "order": 6},
        },
    )
    poll_interval: int = field(
        default=60,
        metadata={
            "description": {"i18n": "email.poll_interval", "default": "IMAP 轮询间隔（秒）"},
            "ui": {"widget": "number", "group": "polling", "order": 7},
        },
    )
    max_retries: int = field(
        default=3,
        metadata={
            "description": {"i18n": "email.max_retries", "default": "连接失败最大重试次数"},
            "ui": {"widget": "number", "group": "polling", "order": 8},
        },
    )


EmailGlobalConfig._schema_meta = {
    "group_labels": {
        "basic": {"i18n": "email.group.basic", "default": "基本设置"},
        "imap": {"i18n": "email.group.imap", "default": "IMAP 设置"},
        "smtp": {"i18n": "email.group.smtp", "default": "SMTP 设置"},
        "polling": {"i18n": "email.group.polling", "default": "轮询设置"},
    }
}  # type: ignore[attr-defined]


@dataclass
class EmailAccountConfig(BotAccountConfig):
    """Email 单个账户配置"""

    email: str = field(
        default="",
        metadata={
            "description": {"i18n": "email.account.email", "default": "邮箱地址"},
            "required": True,
            "secret": True,
            "ui": {"widget": "text", "group": "basic", "order": 1},
        },
    )
    password: str = field(
        default="",
        metadata={
            "description": {"i18n": "email.account.password", "default": "邮箱密码 / 授权码"},
            "required": True,
            "secret": True,
            "ui": {"widget": "password", "group": "basic", "order": 2},
        },
    )
    imap_server: Optional[str] = field(
        default=None,
        metadata={
            "description": {"i18n": "email.account.imap_server", "default": "IMAP 服务器地址（留空使用全局默认）"},
            "ui": {"widget": "text", "group": "imap", "order": 3},
        },
    )
    imap_port: Optional[int] = field(
        default=None,
        metadata={
            "description": {"i18n": "email.account.imap_port", "default": "IMAP 端口（留空使用全局默认）"},
            "ui": {"widget": "number", "group": "imap", "order": 4},
        },
    )
    smtp_server: Optional[str] = field(
        default=None,
        metadata={
            "description": {"i18n": "email.account.smtp_server", "default": "SMTP 服务器地址（留空使用全局默认）"},
            "ui": {"widget": "text", "group": "smtp", "order": 5},
        },
    )
    smtp_port: Optional[int] = field(
        default=None,
        metadata={
            "description": {"i18n": "email.account.smtp_port", "default": "SMTP 端口（留空使用全局默认）"},
            "ui": {"widget": "number", "group": "smtp", "order": 6},
        },
    )
    ssl: bool = field(
        default=True,
        metadata={
            "description": {"i18n": "email.account.ssl", "default": "启用 SSL"},
            "ui": {"widget": "switch", "group": "basic", "order": 7},
        },
    )
    timeout: int = field(
        default=30,
        metadata={
            "description": {"i18n": "email.account.timeout", "default": "连接超时（秒）"},
            "ui": {"widget": "number", "group": "basic", "order": 8},
        },
    )


EmailAccountConfig._schema_meta = {
    "group_labels": {
        "basic": {"i18n": "email.group.basic", "default": "基本设置"},
        "imap": {"i18n": "email.group.imap", "default": "IMAP 设置"},
        "smtp": {"i18n": "email.group.smtp", "default": "SMTP 设置"},
    }
}  # type: ignore[attr-defined]


class EmailAdapter(BaseAdapter):
    """Email 邮件适配器（多账户管理，基于 stdlib smtplib/imaplib 实现）"""

    min_sdk_version = "2.7.1"

    _platform = "email"
    AccountConfigClass = EmailAccountConfig
    ConfigClass = EmailGlobalConfig

    # ------------------------------------------------------------------
    # 行为参数（集中定义；数值变更影响此处列出的调用点）
    # ------------------------------------------------------------------
    # 配置缺失时的 IMAP 轮询间隔（秒）：_poll_emails
    DEFAULT_POLL_INTERVAL = 60
    # 连续失败告警阈值：_poll_emails 达到该次数记一次 warning 并继续轮询
    DEFAULT_MAX_RETRIES = 3
    # SMTP/IMAP 连接与读写超时（秒）：_connect_smtp / _connect_imap
    DEFAULT_TIMEOUT = 30
    # 附件 URL 下载超时（秒）：Send._send
    ATTACHMENT_DOWNLOAD_TIMEOUT = 30

    # ==================== Api DSL（最小集） ====================

    class Api(BaseAdapter.Api):
        """Email 标准 API 动作实现（最小集）

        {!--< tips >!--}
        1. get_self_info → 返回账户邮箱地址
        2. Email 平台无群组/频道/撤回等概念，相关标准动作由默认实现返回 retcode=10002
        {!--< /tips >!--}
        """

        async def get_self_info(self) -> dict:
            account_name, account = self._adapter._resolve_account(self._account_id)
            return self._adapter.make_response(
                data={
                    "user_id": account.email,
                    "user_name": account.email.split("@")[0],
                    "user_displayname": account.email,
                }
            )

        async def get_status(self) -> dict:
            ad = self._adapter
            bots = []
            for name, account in ad.accounts.items():
                bots.append({
                    "self": {"platform": ad.platform, "user_id": account.email, "account_id": name},
                    "online": ad._is_running and name in ad.poll_tasks,
                })
            return ad.make_response(data={"good": any(b["online"] for b in bots), "bots": bots})

        async def get_version(self) -> dict:
            from . import __version__

            return self._adapter.make_response(
                data={"impl": "ErisPulse-EmailAdapter", "version": __version__, "onebot_version": "12"}
            )

        async def get_supported_actions(self) -> dict:
            actions = {"get_self_info", "get_status", "get_version", "get_supported_actions"}
            return self._adapter.make_response(data=sorted(actions))

    class Send(BaseAdapter.Send):
        """邮件发送 DSL

        NOTE: At / AtAll / Reply 由 SendDSL 基类内置，此处不再自定义。
        本类只保留邮件特有方法（Subject / Html / Cc / Bcc / ReplyTo / Attachment 等）。
        """

        def __init__(self, adapter, target_type=None, target_id=None, account_id=None):
            super().__init__(adapter, target_type, target_id, account_id)
            self._subject = ""
            self._html = ""
            self._text = ""
            self._attachments = []
            self._cc = []
            self._bcc = []
            self._reply_to = None
            self._in_reply_to = None  # 用于回复原始邮件的 Message-ID

        def Subject(self, subject: str):
            """设置邮件主题"""
            self._subject = subject
            return self

        def HTML(self, html: str):
            """HTML 别名：与标准 Send 方法命名（全大写）保持一致"""
            return self.Html(html)

        def Html(self, html: str):
            """设置 HTML 内容并发送邮件"""
            self._html = html
            return asyncio.create_task(self._send())

        def MergeForward(self, nodes, title: str = "合并聊天记录"):
            """发送合并转发邮件（正文为折叠 HTML 卡片）

            :param nodes: go-cqhttp 扩展的 OneBot v11 合并转发节点数组（或单节点 dict）
            :param title: 折叠卡标题（未设置主题时同时作为邮件主题）
            :return: asyncio.Task
            """
            if isinstance(nodes, dict):
                nodes = [nodes]
            return asyncio.create_task(
                self._do_send_merge_forward(
                    [n for n in nodes if isinstance(n, dict)], title
                )
            )

        async def _do_send_merge_forward(self, nodes, title: str = "合并聊天记录"):
            html = _build_forward_html(nodes, title)
            if not html:
                return self._adapter.make_error(
                    retcode=10006, message="MergeForward: 节点无有效文本内容"
                )
            if not self._subject:
                self._subject = title
            self._html = _wrap_email_html(html)
            return await self._send()

        def Text(self, text: str):
            """设置纯文本内容并发送邮件"""
            self._text = text
            return asyncio.create_task(self._send())

        def Raw_ob12(self, message, **kwargs):
            """
            发送原始 OneBot12 格式的消息

            :param message: OneBot12 格式的消息段或消息段数组
            :param kwargs: 额外参数（如 subject, reply_to, in_reply_to 等）
            :return: asyncio.Task 对象
            """
            return asyncio.create_task(self._process_raw_ob12(message, **kwargs))

        async def _process_raw_ob12(self, message, **kwargs):
            """
            处理 OneBot12 格式消息并转换为邮件发送

            :param message: OneBot12 格式的消息段或消息段数组
            :param kwargs: 额外参数
            :return: 发送结果
            """
            # 处理额外参数
            if "subject" in kwargs:
                self._subject = kwargs["subject"]
            if "reply_to" in kwargs:
                self._reply_to = kwargs["reply_to"]
            if "in_reply_to" in kwargs:
                self._in_reply_to = kwargs["in_reply_to"]

            # dict 单段先归一为列表，使修饰符同样生效
            if isinstance(message, dict):
                message = [message]

            # 应用修饰符（@/回复等），由基类内置 At/AtAll/Reply 写入
            if isinstance(message, list):
                message = self._apply_modifiers(message)

            # 统一处理为消息段数组
            if not isinstance(message, list):
                self._adapter.logger.warning(
                    "Invalid message format, expected OneBot12 message segment or "
                    f"array, got {type(message).__name__}"
                )
                return self._adapter.make_error(
                    retcode=10002,
                    message="Invalid message format, expected OneBot12 message segment or array",
                )
            segments = message

            # node 段解析：纯 node 列表自动路由合并转发邮件；混合列表降级为纯文本
            if segments and all(
                isinstance(seg, dict) and seg.get("type") == "node" for seg in segments
            ):
                return await self._do_send_merge_forward(segments)

            # 解析消息段
            for segment in segments:
                seg_type = segment.get("type")
                data = segment.get("data", {})

                if seg_type == "text":
                    self._text += data.get("text", "")
                elif seg_type == "node":
                    self._text += _forward_nodes_plain(segment)
                elif seg_type == "mention":
                    # mention 段映射为 Cc（与 At() 修饰器路径一致）
                    user_id = data.get("user_id")
                    if user_id:
                        self._cc.append(str(user_id))
                elif seg_type == "mention_all":
                    # mention_all 段与 AtAll() 修饰器一致，由 _send 加 [Broadcast] 主题标记
                    self._at_all = True
                elif seg_type == "reply":
                    # reply 段映射为 In-Reply-To（与 Reply() 修饰器路径一致）
                    message_id = str(data.get("message_id") or "")
                    if message_id and not self._reply_message_id:
                        self._reply_message_id = message_id
                elif seg_type == "image":
                    self._add_attachment_from_segment(data, "image")
                elif seg_type == "video":
                    self._add_attachment_from_segment(data, "video")
                elif seg_type == "file":
                    self._add_attachment_from_segment(data, "file")
                elif seg_type == "audio":
                    self._add_attachment_from_segment(data, "audio")
                elif seg_type == "markdown":
                    self._html = self._markdown_to_html(data.get("markdown", ""))
                else:
                    self._adapter.logger.warning(f"Unsupported segment type: {seg_type}")
                    self._text += f"\n[Unsupported segment type: {seg_type}]"

            return await self._send()

        def _add_attachment_from_segment(self, data: Dict, content_type: str):
            """从消息段数据登记附件：file 引用优先取标准键 data.file，兼容 url/path/file_id；附件名取 data.filename"""
            file_ref = data.get("file")
            if file_ref is None:
                file_ref = data.get("url") or data.get("path") or data.get("file_id")
            if file_ref is None:
                self._adapter.logger.warning(
                    f"附件段缺少 file/url/path/file_id，已跳过: {data}"
                )
                return

            if isinstance(file_ref, str):
                path = _strip_file_scheme(file_ref)
                if path.startswith("data:"):
                    payload, reason = _decode_data_uri(path)
                    if payload is None:
                        self._adapter.logger.warning(f"附件 data URI 解码失败，已跳过: {reason}")
                        return
                    file_ref = payload
                elif not path.startswith(("http://", "https://")):
                    decoded = _decode_bare_base64(path)
                    if decoded is not None:
                        file_ref = decoded
                    else:
                        file_ref = path
                else:
                    file_ref = path

            self._attachments.append(
                (file_ref, data.get("filename"), f"application/{content_type}")
            )

        def _markdown_to_html(self, markdown: str) -> str:
            """简单的 Markdown 到 HTML 转换"""
            html = markdown
            # 简单的转换规则
            html = html.replace("**", "<strong>").replace("*", "<em>")
            html = html.replace("# ", "<h1>").replace("\n", "<br>")
            return html

        def Attachment(
            self,
            file: Union[str, Path, BinaryIO],
            filename: str = None,
            mime_type: str = "application/octet-stream",
        ):
            """添加附件"""
            # 如果是字符串或Path，检查是否为本地文件路径（排除URL）
            if isinstance(file, (str, Path)):
                # 如果是URL，直接使用，不检查文件存在性
                if isinstance(file, str) and file.startswith(("http://", "https://")):
                    pass
                else:
                    # 本地文件路径，检查文件是否存在
                    file_path = Path(file)
                    if not file_path.exists():
                        raise FileNotFoundError(f"文件不存在: {file_path}")

            self._attachments.append((file, filename, mime_type))
            return self

        def Cc(self, emails: Union[str, List[str]]):
            """设置抄送"""
            if isinstance(emails, str):
                emails = [emails]
            self._cc.extend(emails)
            return self

        def Bcc(self, emails: Union[str, List[str]]):
            """设置密送"""
            if isinstance(emails, str):
                emails = [emails]
            self._bcc.extend(emails)
            return self

        def ReplyTo(self, email: str):
            """设置 Reply-To 回复地址（邮件特有）"""
            self._reply_to = email
            return self

        async def _send(self):
            """内部发送方法"""
            adapter = self._adapter
            ctx = self.send_context
            target_id = ctx.get("target_id")
            account_name = ctx.get("account_id")

            if not adapter.accounts:
                raise ValueError("No email account configured")

            # 多账户解析：未指定时使用第一个账户
            account_name, account = adapter._resolve_account(account_name)

            # 构建邮件
            msg = MIMEMultipart()
            msg["From"] = account.email
            msg["To"] = target_id if target_id else account.email
            msg["Subject"] = self._subject

            # 处理抄送（包含 At 方法添加的邮件 —— At 由基类内置，映射到 _at_user_ids）
            all_cc = list(self._cc)
            for at_id in getattr(self, "_at_user_ids", []) or []:
                all_cc.append(str(at_id))
            if getattr(self, "_at_all", False):
                # @全体成员：在主题中添加 [Broadcast] 标记
                if not msg["Subject"].startswith("[Broadcast]"):
                    msg["Subject"] = f"[Broadcast] {msg['Subject']}"

            if all_cc:
                msg["Cc"] = ", ".join(all_cc)
            if self._bcc:
                msg["Bcc"] = ", ".join(self._bcc)
            if self._reply_to:
                msg["Reply-To"] = self._reply_to
            in_reply_to = self._in_reply_to or getattr(self, "_reply_message_id", None)
            if in_reply_to:
                msg["In-Reply-To"] = str(in_reply_to)
                msg["References"] = str(in_reply_to)

            # 添加正文
            if self._text:
                msg.attach(MIMEText(self._text, "plain"))
            if self._html:
                msg.attach(MIMEText(self._html, "html"))

            # 添加附件（下载/读取失败时告警并跳过该附件）
            for attachment in self._attachments:
                file, filename, mime_type = attachment

                if isinstance(file, bytes):
                    file_data = file
                elif isinstance(file, (str, Path)):
                    source = str(file)
                    if source.startswith(("http://", "https://")):
                        # 通过 sdk.client.get 下载 URL 内容
                        try:
                            resp = await client.get(source, timeout=adapter.ATTACHMENT_DOWNLOAD_TIMEOUT)
                            if hasattr(resp, "status") and resp.status >= 400:
                                adapter.logger.warning(
                                    f"下载附件失败，已跳过: {source} (HTTP {resp.status})"
                                )
                                continue
                            file_data = await resp.read()
                        except Exception as e:
                            adapter.logger.warning(f"下载附件失败，已跳过: {source} ({e})")
                            continue
                        if not filename:
                            # 文件名取 URL 路径最后一段（不含 query/fragment）
                            filename = unquote(urlparse(source).path.split("/")[-1]) or None
                    else:
                        # 本地文件路径
                        try:
                            with open(source, "rb") as f:
                                file_data = f.read()
                        except Exception as e:
                            adapter.logger.warning(f"读取附件失败，已跳过: {source} ({e})")
                            continue
                        if not filename:
                            filename = Path(source).name
                else:
                    # file-like 对象
                    try:
                        file_data = file.read()
                    except Exception as e:
                        adapter.logger.warning(f"读取附件流失败，已跳过: {e}")
                        continue

                if not filename:
                    filename = _default_attachment_filename(file_data)

                part = MIMEApplication(file_data, Name=filename)
                part["Content-Disposition"] = f'attachment; filename="{filename}"'
                msg.attach(part)

            # 发送邮件
            message_id = uuid.uuid4().hex
            msg["Message-ID"] = message_id

            try:
                raw_response = await adapter._send_email(account_name, msg)
                response = adapter.make_response(
                    status="ok",
                    retcode=0,
                    data={
                        "message_id": message_id,
                        "time": time.time(),
                    },
                    message_id=message_id,
                    message="",
                    raw=raw_response,
                )
                response["email_raw"] = raw_response
                return response
            except Exception as e:
                adapter.logger.error(i18n.t("email.send_failed", error=e, default="发送邮件失败: {error}"))
                # SMTP 拒绝（收件人/发件人/数据/认证被拒）→ 34100；连接类失败 → 33001
                smtp_reject = (
                    smtplib.SMTPRecipientsRefused,
                    smtplib.SMTPSenderRefused,
                    smtplib.SMTPDataError,
                    smtplib.SMTPAuthenticationError,
                )
                retcode = 34100 if isinstance(e, smtp_reject) else 33001
                err = adapter.make_error(retcode=retcode, message=str(e), raw=None)
                err["email_raw"] = None
                return err

    def __init__(self, sdk_ref=None):
        super().__init__(sdk_ref)
        # 连接池
        self.smtp_connections: Dict[str, smtplib.SMTP] = {}
        self.imap_connections: Dict[str, "imaplib.IMAP4_SSL"] = {}
        # 轮询任务
        self.poll_tasks: Dict[str, asyncio.Task] = {}
        # 运行状态
        self._is_running = False
        self._register_i18n()
        self._check_framework_version()
        self._get_logger().info(f"EmailAdapter v{__version__} 已加载")

    @staticmethod
    def _parse_version(version_str: str) -> tuple:
        """解析版本号为可比较的三元组（忽略 dev/预发布后缀，如 2.8.0-dev.3 → (2, 8, 0)）"""
        parts = []
        for piece in str(version_str).split("."):
            digits = "".join(ch for ch in piece if ch.isdigit())
            parts.append(int(digits) if digits else 0)
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts[:3])

    def _check_framework_version(self):
        """软依赖检测：框架版本过低时打警告（不阻断加载）"""
        try:
            from importlib.metadata import version as _pkg_version

            raw = _pkg_version("ErisPulse")
        except Exception as e:
            # 框架版本不可读（源码运行/未安装元数据）时跳过检测
            self._get_logger().debug(f"框架版本检测跳过(无法读取版本): {e}")
            return
        try:
            if self._parse_version(raw) < MIN_FRAMEWORK_VERSION:
                self._get_logger().warning(
                    f"当前 ErisPulse 版本 {raw} 过低：EmailAdapter v{__version__} 需要 >= "
                    f"{'.'.join(map(str, MIN_FRAMEWORK_VERSION))}"
                    "（spawn_background 等特性），"
                    "部分功能可能不可用，建议升级框架"
                )
        except Exception as e:
            # 版本号解析失败不阻断加载
            self._get_logger().debug(f"框架版本解析失败(跳过比较): {raw!r}: {e}")

    def _register_i18n(self):
        """注册配置字段与日志消息的 i18n 翻译"""
        try:
            from ErisPulse.runtime.config_schema import register_config_i18n
            register_config_i18n(EmailGlobalConfig, "zh-CN", domain="email")
            register_config_i18n(EmailAccountConfig, "zh-CN", domain="email")
            register_config_i18n(EmailGlobalConfig, "en", {
                "email.imap_server": "Default IMAP server address",
                "email.imap_port": "Default IMAP port",
                "email.smtp_server": "Default SMTP server address",
                "email.smtp_port": "Default SMTP port",
                "email.ssl": "Whether to enable SSL by default",
                "email.timeout": "Default connection timeout (seconds)",
                "email.poll_interval": "IMAP polling interval (seconds)",
                "email.max_retries": "Max retries for failed connections",
                "email.account.email": "Email address",
                "email.account.password": "Email password / authorization code",
                "email.account.imap_server": "IMAP server address (leave empty to use global default)",
                "email.account.imap_port": "IMAP port (leave empty to use global default)",
                "email.account.smtp_server": "SMTP server address (leave empty to use global default)",
                "email.account.smtp_port": "SMTP port (leave empty to use global default)",
                "email.account.ssl": "Enable SSL",
                "email.account.timeout": "Connection timeout (seconds)",
                "email.group.basic": "Basic",
                "email.group.imap": "IMAP",
                "email.group.smtp": "SMTP",
                "email.group.polling": "Polling",
            }, domain="email")
            register_config_i18n(EmailAccountConfig, "en", {
                "email.account.email": "Email address",
                "email.account.password": "Email password / authorization code",
                "email.account.imap_server": "IMAP server address (leave empty to use global default)",
                "email.account.imap_port": "IMAP port (leave empty to use global default)",
                "email.account.smtp_server": "SMTP server address (leave empty to use global default)",
                "email.account.smtp_port": "SMTP port (leave empty to use global default)",
                "email.account.ssl": "Enable SSL",
                "email.account.timeout": "Connection timeout (seconds)",
                "email.group.basic": "Basic",
                "email.group.imap": "IMAP",
                "email.group.smtp": "SMTP",
            }, domain="email")
        except Exception as e:
            # i18n 注册失败时文案走 i18n.t 的 default 兜底（软降级）
            self._get_logger().debug(f"i18n en 注册失败(使用兜底文案): {e}")

        zh_CN = {
            "email.config_migrated": "已迁移旧版 [EmailAdapter.global] 配置到 [EmailAdapter]",
            "email.old_config_detected": "检测到旧格式配置，建议迁移到 EmailAdapter.accounts 下",
            "email.no_config_found": "未找到配置文件，创建默认账户配置",
            "email.save_default_failed": "保存默认账户配置失败: {error}",
            "email.account_missing_credentials": "账户 {name} 缺少 email 或 password 配置，已跳过",
            "email.accounts_loaded": "Email 适配器初始化完成，共加载 {count} 个账户",
            "email.no_enabled_accounts": "没有找到任何启用的 Email 账户配置",
            "email.adapter_started": "Email 适配器启动完成，共 {count} 个账户",
            "email.adapter_shutdown": "Email 适配器已关闭",
            "email.smtp_error": "SMTP 错误: {error}",
            "email.polling_error": "轮询 {name} 出错: {error}",
            "email.reconnect_failed": "重连 {max} 次后仍失败",
            "email.smtp_connect_failed": "SMTP 连接失败 {name}: {error}",
            "email.send_failed": "发送邮件失败: {error}",
            "email.unsupported_endpoint": "不支持的端点: {endpoint}",
            "email.smtp_not_configured": "SMTP 服务器或端口未配置（账户 {name}），请检查全局配置或账户配置",
            "email.imap_not_configured": "IMAP 服务器或端口未配置（账户 {name}），请检查全局配置或账户配置",
        }
        en = {
            "email.config_migrated": "Migrated legacy [EmailAdapter.global] config to [EmailAdapter]",
            "email.old_config_detected": "Old config format detected, please migrate to EmailAdapter.accounts",
            "email.no_config_found": "No config found, creating default account config",
            "email.save_default_failed": "Failed to save default account config: {error}",
            "email.account_missing_credentials": "Account {name} missing email or password, skipped",
            "email.accounts_loaded": "Email adapter initialized, loaded {count} account(s)",
            "email.no_enabled_accounts": "No enabled Email account config found",
            "email.adapter_started": "Email adapter started, {count} account(s) total",
            "email.adapter_shutdown": "Email adapter shut down",
            "email.smtp_error": "SMTP error: {error}",
            "email.polling_error": "Polling error for {name}: {error}",
            "email.reconnect_failed": "Failed to reconnect after {max} attempts",
            "email.smtp_connect_failed": "Failed to connect SMTP for {name}: {error}",
            "email.send_failed": "Failed to send email: {error}",
            "email.unsupported_endpoint": "Unsupported endpoint: {endpoint}",
            "email.smtp_not_configured": "SMTP server or port not configured (account {name}), please check global or account config",
            "email.imap_not_configured": "IMAP server or port not configured (account {name}), please check global or account config",
        }
        try:
            i18n.register("zh-CN", zh_CN, domain="email")
            i18n.register("en", en, domain="email")
        except Exception as e:
            # i18n 注册失败时文案走 i18n.t 的 default 兜底（软降级）
            self._get_logger().debug(f"i18n zh-CN/en 注册失败(使用兜底文案): {e}")

    def _get_config_key(self) -> str:
        return "EmailAdapter"

    def _load_config(self):
        """加载全局配置，兼容旧版 [EmailAdapter.global] 迁移"""
        key = self._get_config_key()
        data = config_mgr.getConfig(key)
        if isinstance(data, dict) and isinstance(data.get("global"), dict):
            old_global = data.pop("global")
            for k, v in old_global.items():
                data.setdefault(k, v)
            config_mgr.setConfig(key, data, immediate=True)
            self._get_logger().info(i18n.t("email.config_migrated", default="已迁移旧版 [EmailAdapter.global] 配置到 [EmailAdapter]"))
        return super()._load_config()

    def _load_accounts(self) -> dict:
        """多账户：返回 {name: EmailAccountConfig}，将全局默认值合并到每个账户"""
        key = "EmailAdapter.accounts"
        data = config_mgr.getConfig(key)

        if not data:
            # 兼容旧格式：直接放在 EmailAdapter 下的 email/password
            old_config = config_mgr.getConfig("EmailAdapter")
            if old_config and ("email" in old_config or "accounts" not in old_config):
                self._get_logger().warning(
                    i18n.t("email.old_config_detected", default="检测到旧格式配置，建议迁移到 EmailAdapter.accounts 下")
                )
                data = {
                    "default": {
                        "email": old_config.get("email", "user@example.com"),
                        "password": old_config.get("password", "password"),
                        "enabled": True,
                    }
                }
            else:
                self._get_logger().info(i18n.t("email.no_config_found", default="未找到配置文件，创建默认账户配置"))
                data = {
                    "default": {
                        "email": "user@example.com",
                        "password": "password",
                        "enabled": True,
                    }
                }
                try:
                    config_mgr.setConfig(key, data)
                except Exception as e:
                    self._get_logger().error(i18n.t("email.save_default_failed", error=e, default="保存默认账户配置失败: {error}"))

        # 全局默认值（来自 ConfigClass 实例，实时读取）
        global_defaults = {}
        try:
            cfg = self.cfg
            if cfg is not None:
                for k in (
                    "imap_server",
                    "imap_port",
                    "smtp_server",
                    "smtp_port",
                    "ssl",
                    "timeout",
                ):
                    global_defaults[k] = getattr(cfg, k, None)
        except Exception as e:
            # 全局默认值不可读时仅使用账户级配置（软降级）
            self._get_logger().debug(f"读取全局默认配置失败(仅用账户级配置): {e}")

        accounts = {}
        for name, account_data in data.items():
            if not isinstance(account_data, dict):
                continue

            # 合并全局默认值（账户级配置优先，但 None 值不覆盖全局默认）
            merged = dict(global_defaults)
            # 兼容旧版嵌套 server 子结构
            server_block = account_data.get("server", {})
            if isinstance(server_block, dict):
                merged.update({k: v for k, v in server_block.items() if v is not None})
            merged.update({k: v for k, v in account_data.items() if k != "server" and v is not None and v != ""})

            if not merged.get("email") or not merged.get("password"):
                self._get_logger().error(i18n.t("email.account_missing_credentials", name=name, default="账户 {name} 缺少 email 或 password 配置，已跳过"))
                continue

            instance = dict_to_dataclass(EmailAccountConfig, merged)
            instance.name = name
            accounts[name] = instance

        self._get_logger().info(i18n.t("email.accounts_loaded", count=len(accounts), default="Email 适配器初始化完成，共加载 {count} 个账户"))
        return accounts

    async def _send_email(self, account_id: str, msg: MIMEMultipart) -> Dict:
        """通过 SMTP 发送邮件（阻塞调用在线程池执行，失败后重连重试一次）

        :param account_id: [str] 账户名。
        :param msg: [MIMEMultipart] 待发送邮件对象。
        :return: [Dict] 发送结果（success / message_id / account 等）。
        :raises Exception: 重连重试后仍失败时抛出。
        """
        account = self.accounts[account_id]
        response = {
            "success": False,
            "message_id": msg.get("Message-ID", ""),
            "account": account.email,
        }

        try:
            if account_id not in self.smtp_connections:
                await self._connect_smtp(account_id)

            smtp = self.smtp_connections[account_id]
            await asyncio.to_thread(smtp.send_message, msg)
            response["success"] = True
            response["message"] = "Email sent successfully"
        except Exception as e:
            self.logger.error(i18n.t("email.smtp_error", error=e, default="SMTP 错误: {error}"))
            # 尝试重新连接
            old = self.smtp_connections.pop(account_id, None)
            if old is not None:
                await asyncio.to_thread(self._quit_smtp, old)
            try:
                await self._connect_smtp(account_id)
                smtp = self.smtp_connections[account_id]
                await asyncio.to_thread(smtp.send_message, msg)
                response["success"] = True
                response["message"] = "Email sent successfully after reconnect"
            except Exception as retry_error:
                response["error"] = str(retry_error)
                response["message"] = str(retry_error)
                raise

        return response

    @staticmethod
    def _quit_smtp(smtp: "smtplib.SMTP") -> None:
        """关闭 SMTP 连接（线程池内执行）；关闭失败记 debug 不抛出

        :param smtp: [smtplib.SMTP] SMTP 连接对象。
        :return: [None] 无返回值。
        """
        try:
            smtp.quit()
        except Exception as e:
            # 关闭失败不阻塞清理（best-effort），debug 留痕
            logging.getLogger(__name__).debug(f"关闭 SMTP 连接失败(忽略): {e}")

    @staticmethod
    def _open_smtp(
        host: str,
        port: int,
        use_ssl: bool,
        timeout: int,
        email_addr: str,
        password: str,
    ) -> "smtplib.SMTP":
        """建立 SMTP 连接并登录（阻塞调用，线程池内执行）

        :param host: [str] SMTP 服务器地址。
        :param port: [int] SMTP 端口。
        :param use_ssl: [bool] 是否使用 SSL。
        :param timeout: [int] 连接与读写超时（秒）。
        :param email_addr: [str] 登录邮箱地址。
        :param password: [str] 登录密码 / 授权码。
        :return: [smtplib.SMTP] 已登录的 SMTP 连接。
        :raises OSError: 连接失败或读写超时。
        :raises smtplib.SMTPException: 登录失败。
        """
        context = ssl.create_default_context()
        if use_ssl:
            smtp = smtplib.SMTP_SSL(
                host=host,
                port=port,
                timeout=timeout,
                context=context,
            )
        else:
            smtp = smtplib.SMTP(
                host=host,
                port=port,
                timeout=timeout,
            )
        try:
            smtp.login(email_addr, password)
        except Exception:
            try:
                smtp.close()
            except Exception as close_err:
                # 登录失败后的连接释放属 best-effort 清理，原始异常继续上抛
                logging.getLogger(__name__).debug(f"登录失败后关闭 SMTP 连接失败(忽略): {close_err}")
            raise
        return smtp

    async def _connect_smtp(self, account_id: str) -> None:
        """连接 SMTP 服务器（连接与登录经 asyncio.to_thread 执行）

        :param account_id: [str] 账户名。
        :return: [None] 无返回值。
        :raises ValueError: SMTP 服务器或端口未配置。
        :raises OSError: 连接失败或超时。
        :raises smtplib.SMTPException: 登录失败。
        """
        account = self.accounts[account_id]

        # 账户级配置优先，缺失时回退到全局配置
        try:
            cfg = self.cfg
        except Exception:
            cfg = None

        smtp_server = account.smtp_server or (cfg.smtp_server if cfg else None)
        smtp_port = account.smtp_port or (cfg.smtp_port if cfg else None)
        use_ssl = account.ssl if account.ssl is not None else (cfg.ssl if cfg else True)
        timeout = account.timeout or (cfg.timeout if cfg else None) or self.DEFAULT_TIMEOUT

        if not smtp_server or not smtp_port:
            raise ValueError(
                i18n.t("email.smtp_not_configured", name=account_id, default="SMTP 服务器或端口未配置（账户 {name}），请检查全局配置或账户配置")
            )

        old = self.smtp_connections.pop(account_id, None)
        if old is not None:
            await asyncio.to_thread(self._quit_smtp, old)

        smtp = await asyncio.to_thread(
            self._open_smtp,
            smtp_server,
            smtp_port,
            use_ssl,
            timeout,
            account.email,
            account.password,
        )
        self.smtp_connections[account_id] = smtp

    @staticmethod
    def _logout_imap(imap: "imaplib.IMAP4_SSL") -> None:
        """关闭 IMAP 连接（线程池内执行）；关闭失败记 debug 不抛出

        :param imap: [imaplib.IMAP4_SSL] IMAP 连接对象。
        :return: [None] 无返回值。
        """
        try:
            imap.logout()
        except Exception as e:
            # 关闭失败不阻塞清理（best-effort），debug 留痕
            logging.getLogger(__name__).debug(f"关闭 IMAP 连接失败(忽略): {e}")

    @staticmethod
    def _open_imap(
        host: str,
        port: int,
        timeout: int,
        email_addr: str,
        password: str,
    ) -> "imaplib.IMAP4_SSL":
        """建立 IMAP 连接、登录并选中 INBOX（阻塞调用，线程池内执行）

        :param host: [str] IMAP 服务器地址。
        :param port: [int] IMAP 端口。
        :param timeout: [int] 连接与读写超时（秒）。
        :param email_addr: [str] 登录邮箱地址。
        :param password: [str] 登录密码 / 授权码。
        :return: [imaplib.IMAP4_SSL] 已登录并选中 INBOX 的 IMAP 连接。
        :raises OSError: 连接失败或读写超时。
        :raises imaplib.IMAP4.error: 登录或选择邮箱失败。
        """
        context = ssl.create_default_context()
        imap = imaplib.IMAP4_SSL(
            host=host, port=port, ssl_context=context, timeout=timeout
        )
        try:
            imap.login(email_addr, password)
            imap.select("INBOX")
        except Exception:
            EmailAdapter._logout_imap(imap)
            raise
        return imap

    async def _connect_imap(self, account_id: str) -> None:
        """连接 IMAP 服务器（连接、登录与 SELECT 经 asyncio.to_thread 执行）

        :param account_id: [str] 账户名。
        :return: [None] 无返回值。
        :raises ValueError: IMAP 服务器或端口未配置。
        :raises OSError: 连接失败或超时。
        :raises imaplib.IMAP4.error: 登录或选择邮箱失败。
        """
        account = self.accounts[account_id]

        # 账户级配置优先，缺失时回退到全局配置
        try:
            cfg = self.cfg
        except Exception:
            cfg = None

        imap_server = account.imap_server or (cfg.imap_server if cfg else None)
        imap_port = account.imap_port or (cfg.imap_port if cfg else None)
        timeout = account.timeout or (cfg.timeout if cfg else None) or self.DEFAULT_TIMEOUT

        if not imap_server or not imap_port:
            raise ValueError(
                i18n.t("email.imap_not_configured", name=account_id, default="IMAP 服务器或端口未配置（账户 {name}），请检查全局配置或账户配置")
            )

        old = self.imap_connections.pop(account_id, None)
        if old is not None:
            await asyncio.to_thread(self._logout_imap, old)

        imap = await asyncio.to_thread(
            self._open_imap,
            imap_server,
            imap_port,
            timeout,
            account.email,
            account.password,
        )
        self.imap_connections[account_id] = imap

    @staticmethod
    def _fetch_unseen_sync(imap: "imaplib.IMAP4_SSL") -> List[bytes]:
        """读取未读邮件原始字节（阻塞调用，线程池内执行）

        :param imap: [imaplib.IMAP4_SSL] IMAP 连接对象。
        :return: [List[bytes]] 未读邮件原始 RFC822 字节列表。
        """
        imap.noop()  # 保持连接活跃
        status, messages = imap.search(None, "UNSEEN")
        if status != "OK" or not messages or not messages[0]:
            return []
        raws = []
        for num in messages[0].split():
            status, data = imap.fetch(num, "(RFC822)")
            if status == "OK" and data and isinstance(data[0], tuple) and len(data[0]) > 1:
                raws.append(data[0][1])
        return raws

    async def _drop_imap(self, account_id: str) -> None:
        """丢弃账户 IMAP 连接（logout 经线程池执行）

        :param account_id: [str] 账户名。
        :return: [None] 无返回值。
        """
        imap = self.imap_connections.pop(account_id, None)
        if imap is not None:
            await asyncio.to_thread(self._logout_imap, imap)

    async def _poll_emails(self, account_id: str):
        """IMAP 轮询循环；连接/读取失败按轮询间隔软降级重试，不退出循环

        :param account_id: [str] 账户名。
        :return: [None] 无返回值；``self._is_running`` 为 False 时退出。
        """
        poll_interval = self.DEFAULT_POLL_INTERVAL
        max_retries = self.DEFAULT_MAX_RETRIES
        try:
            cfg = self.cfg
            poll_interval = (
                getattr(cfg, "poll_interval", None) or poll_interval
            )
            max_retries = getattr(cfg, "max_retries", None) or max_retries
        except Exception as e:
            # 配置不可读时使用类默认轮询间隔与重试次数
            self.logger.debug(f"读取轮询配置失败(使用默认值): {e}")

        consecutive_failures = 0
        while self._is_running:
            try:
                imap = self.imap_connections.get(account_id)
                if imap is None:
                    await self._connect_imap(account_id)
                    imap = self.imap_connections[account_id]

                # IMAP 读写在线程池执行，事件循环不被阻塞
                raw_messages = await asyncio.to_thread(self._fetch_unseen_sync, imap)
                for raw_email in raw_messages:
                    email_message = email.message_from_bytes(raw_email)
                    event = self._convert_email_to_event(email_message, account_id)
                    await adapter_mgr.emit(event)
                consecutive_failures = 0
            except asyncio.CancelledError:
                return
            except Exception as e:
                consecutive_failures += 1
                self.logger.warning(i18n.t("email.polling_error", name=account_id, error=e, default="轮询 {name} 出错: {error}"))
                await self._drop_imap(account_id)
                if consecutive_failures == max_retries:
                    self.logger.warning(
                        i18n.t("email.reconnect_failed", max=max_retries, default="重连 {max} 次后仍失败")
                    )
            await asyncio.sleep(poll_interval)

    def _convert_email_to_event(
        self, email_message: email.message.Message, account_id: str
    ) -> Dict:
        """
        将邮件转换为 OneBot12 标准事件

        遵循 ErisPulse 适配器标准化转换规范：
        - user_id 为纯邮箱地址，user_nickname 为发件人显示名
        - message 为标准 OB12 消息段（text + file + image）
        - disposition=attachment 部件转 file 段，disposition=inline 的
          image/* 部件转 image 段；媒体段 data.file 为原始 bytes，
          data.name 为文件名，data.size 为字节数
        - email_raw 与顶层 attachments 保留完整原始数据（向后兼容）
        """
        from email.utils import parseaddr

        # 确定原始事件类型
        references = email_message.get("References", "")
        in_reply_to = email_message.get("In-Reply-To", "")

        if references or in_reply_to:
            raw_event_type = "email_reply"
        else:
            raw_event_type = "email_new"

        # 解析邮件头
        def decode_header(header):
            from email.header import decode_header

            decoded = decode_header(header)
            parts = []
            for part, encoding in decoded:
                if isinstance(part, bytes):
                    try:
                        part = part.decode(encoding or "utf-8")
                    except Exception:
                        part = part.decode("utf-8", errors="replace")
                parts.append(part)
            return "".join(parts)

        subject = decode_header(email_message.get("Subject", ""))
        from_ = decode_header(email_message.get("From", ""))
        to = decode_header(email_message.get("To", ""))
        date = email_message.get("Date", "")

        # 从 From 头提取纯邮箱地址和显示名
        # "Saber" <wsu2059@qq.com> -> ("Saber", "wsu2059@qq.com")
        display_name, clean_email = parseaddr(from_)
        if not display_name:
            display_name = clean_email

        # 解析正文和附件
        text_content = ""
        html_content = ""
        attachments = []
        inline_images = []

        for part in email_message.walk():
            content_type = part.get_content_type()
            content_disposition = str(part.get("Content-Disposition"))

            if "attachment" in content_disposition:
                filename = part.get_filename()
                payload = part.get_payload(decode=True)
                if filename and payload is not None:
                    filename = decode_header(filename)
                    attachments.append(
                        {
                            "filename": filename,
                            "content_type": content_type,
                            "size": len(payload),
                            "data": payload,
                        }
                    )
            elif "inline" in content_disposition and content_type.startswith("image/"):
                payload = part.get_payload(decode=True)
                if payload is not None:
                    filename = part.get_filename()
                    filename = (
                        decode_header(filename)
                        if filename
                        else f"inline.{content_type.split('/', 1)[1]}"
                    )
                    inline_images.append(
                        {
                            "filename": filename,
                            "content_type": content_type,
                            "size": len(payload),
                            "data": payload,
                        }
                    )
            elif content_type == "text/plain":
                payload = part.get_payload(decode=True)
                try:
                    text_content = payload.decode("utf-8")
                except UnicodeDecodeError:
                    try:
                        text_content = payload.decode("gbk")
                    except UnicodeDecodeError:
                        text_content = payload.decode("utf-8", errors="replace")
            elif content_type == "text/html":
                payload = part.get_payload(decode=True)
                try:
                    html_content = payload.decode("utf-8")
                except UnicodeDecodeError:
                    try:
                        html_content = payload.decode("gbk")
                    except UnicodeDecodeError:
                        html_content = payload.decode("utf-8", errors="replace")

        account = self.accounts.get(account_id)
        self_email = account.email if account else account_id

        # 构建 OB12 标准消息段
        message_segments = []

        # 正文文本段
        if text_content:
            message_segments.append(
                {"type": "text", "data": {"text": text_content}}
            )
        elif html_content and not text_content:
            # 无纯文本时，从 HTML 提取简单文本
            import re
            simple_text = re.sub(r"<[^>]+>", "", html_content).strip()
            if simple_text:
                message_segments.append(
                    {"type": "text", "data": {"text": simple_text}}
                )

        # 附件转为 OB12 file 消息段（data.file 为原始 bytes）
        for att in attachments:
            message_segments.append(
                {
                    "type": "file",
                    "data": {
                        "file": att["data"],
                        "name": att["filename"],
                        "file_name": att["filename"],
                        "size": att["size"],
                    },
                }
            )

        # inline 图片转为 OB12 image 消息段（data.file 为原始 bytes）
        for img in inline_images:
            message_segments.append(
                {
                    "type": "image",
                    "data": {
                        "file": img["data"],
                        "name": img["filename"],
                        "size": img["size"],
                    },
                }
            )

        # 确保至少有一个消息段
        if not message_segments:
            message_segments.append({"type": "text", "data": {"text": subject or ""}})

        # 构建标准事件
        # Message-ID 缺失时回退 uuid，避免事件 id 重复被下游去重吞掉邮件
        message_id = str(email_message.get("Message-ID") or uuid.uuid4())
        return {
            "id": message_id,
            "message_id": message_id,
            "time": self._parse_email_date(date),
            "type": "message",
            "detail_type": "private",
            "platform": "email",
            "self": {"platform": "email", "user_id": self_email},
            "message": message_segments,
            "alt_message": subject or text_content[:50] if text_content else "",
            "user_id": clean_email or from_,
            "user_nickname": display_name,
            # 邮件扩展字段
            "email_subject": subject,
            "email_from": clean_email or from_,
            # 平台原始数据（向后兼容）
            "email_raw": {
                "subject": subject,
                "from": from_,
                "to": to,
                "date": date,
                "message_id": email_message.get("Message-ID", ""),
                "references": email_message.get("References", ""),
                "in_reply_to": email_message.get("In-Reply-To", ""),
                "cc": decode_header(email_message.get("Cc", "")),
                "bcc": decode_header(email_message.get("Bcc", "")),
                "text_content": text_content,
                "html_content": html_content,
                "attachments": [att["filename"] for att in attachments],
            },
            "email_raw_type": raw_event_type,
            # 向后兼容：保留顶层 attachments
            "attachments": attachments,
        }

    def _parse_email_date(self, date_str: str) -> int:
        from email.utils import parsedate_to_datetime

        try:
            dt = parsedate_to_datetime(date_str)
            return int(dt.timestamp())
        except ValueError:
            return int(time.time())

    async def call_api(self, endpoint: str, _account_id: str = None, **params):
        """调用平台 API（send / send_html / send_raw）

        :param endpoint: [str] 动作端点。
        :param _account_id: [str | None] 账户名（旧参数名，与 ``params["account_id"]`` 双兼容）。
        :param params: 动作参数（target_type / target_id / content / html / message 等）。
        :return: [dict] 标准响应或失败响应。
        """
        # 多账户解析（确保账户存在，未指定时使用默认账户）
                # 标准字段 account_id 与旧名 _account_id 双兼容（ApiDSL.Using 传标准名）
        account_id = params.pop("account_id", None) or _account_id
        account_name, account = self._resolve_account(account_id)

        if endpoint == "send":
            send_instance = self.Send(
                self,
                target_type=params.get("target_type"),
                target_id=params.get("recvId") or params.get("target_id"),
                account_id=account_name,
            )
            return await send_instance.Text(params.get("content", ""))
        elif endpoint == "send_html":
            send_instance = self.Send(
                self,
                target_type=params.get("target_type"),
                target_id=params.get("recvId") or params.get("target_id"),
                account_id=account_name,
            )
            return await send_instance.Html(params.get("html", ""))
        elif endpoint == "send_raw":
            # 支持 Raw_ob12 方法调用
            send_instance = self.Send(
                self,
                target_type=params.get("target_type"),
                target_id=params.get("target_id"),
                account_id=account_name,
            )
            task = send_instance.Raw_ob12(
                params.get("message"),
                **{
                    k: v
                    for k, v in params.items()
                    if k not in ["message", "target_type", "target_id", "account_id"]
                },
            )
            return await task
        else:
            return self.make_error(
                retcode=10002,
                message=i18n.t("email.unsupported_endpoint", endpoint=endpoint, default="不支持的端点: {endpoint}"),
                raw=None,
            )

    async def start(self):
        """启动适配器：建立 SMTP 连接并启动各账户 IMAP 轮询任务

        :return: [None] 无返回值；无启用账户时直接返回。
        """
        if not self.enabled_accounts:
            self.logger.warning(i18n.t("email.no_enabled_accounts", default="没有找到任何启用的 Email 账户配置"))
            return

        self._is_running = True

        # 连接所有 SMTP 服务器并对每个账户 emit connect
        for account_name, account in self.enabled_accounts.items():
            try:
                await self._connect_smtp(account_name)
            except Exception as e:
                self.logger.error(
                    i18n.t("email.smtp_connect_failed", name=account_name, error=e, default="SMTP 连接失败 {name}: {error}")
                )
            try:
                await self.emit_meta("connect", account.email)
            except Exception as e:
                # connect meta 事件发送失败不阻塞启动（软降级）
                self.logger.warning(f"账户 {account_name} 发送 connect meta 失败(软降级): {e}")

        # 启动轮询任务（仅对配置了 IMAP 的账户）
        for account_name, account in self.enabled_accounts.items():
            if account.imap_server:
                coro = self._poll_emails(account_name)
                # 生命周期任务使用 spawn_background（owner 归属，shutdown 自动回收）
                self.poll_tasks[account_name] = (
                    spawn_background(coro) if spawn_background is not None else asyncio.create_task(coro)
                )

        self.logger.info(
            i18n.t("email.adapter_started", count=len(self.enabled_accounts), default="Email 适配器启动完成，共 {count} 个账户")
        )

    async def shutdown(self):
        """关闭适配器：取消轮询任务并关闭全部 SMTP/IMAP 连接

        :return: [None] 无返回值。
        """
        self._is_running = False

        # 取消所有轮询任务
        for task in self.poll_tasks.values():
            if not task.done():
                task.cancel()
        if self.poll_tasks:
            await asyncio.gather(*self.poll_tasks.values(), return_exceptions=True)
        self.poll_tasks.clear()

        # 关闭所有 SMTP 连接（阻塞调用在线程池执行）
        for account_id, smtp in self.smtp_connections.items():
            await asyncio.to_thread(self._quit_smtp, smtp)
        self.smtp_connections.clear()

        # 关闭所有 IMAP 连接（阻塞调用在线程池执行）
        for account_id, imap in self.imap_connections.items():
            await asyncio.to_thread(self._logout_imap, imap)
        self.imap_connections.clear()

        # 对每个账户 emit disconnect
        for account_name, account in self.enabled_accounts.items():
            try:
                await self.emit_meta("disconnect", account.email)
            except Exception as e:
                # 关闭期 disconnect meta 事件发送失败不阻塞清理
                self.logger.debug(f"账户 {account_name} 关闭时发送 disconnect meta 失败(忽略): {e}")

        try:
            unregister_platform_event_methods("email")
        except Exception as e:
            # 关闭期平台事件方法注销属 best-effort 清理
            self.logger.debug(f"注销平台事件方法失败(忽略): {e}")

        self.logger.info(i18n.t("email.adapter_shutdown", default="Email 适配器已关闭"))
