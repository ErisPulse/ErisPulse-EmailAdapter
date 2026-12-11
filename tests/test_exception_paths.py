"""异常路径：登录失败清理留痕、轮询超时软重试、坏邮件字节软降级（离线桩）。"""

import asyncio
import logging
import smtplib
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import AsyncMock

import pytest

from EmailAdapter import Core
from EmailAdapter.Core import EmailAdapter


_ACCOUNT = SimpleNamespace(
    email="bot@example.invalid",
    password="stub-token",
    imap_server="imap.example.invalid",
    imap_port=993,
    smtp_server="smtp.example.invalid",
    smtp_port=465,
    ssl=True,
    timeout=7,
)


class _HarnessAdapter(EmailAdapter):
    """绕过框架配置加载的测试适配器，日志走标准 logging 供 caplog 捕获。"""

    accounts: ClassVar[dict] = {"default": _ACCOUNT}
    cfg: ClassVar[SimpleNamespace] = SimpleNamespace(
        poll_interval=0.01,
        max_retries=2,
        timeout=7,
        imap_server="imap.example.invalid",
        imap_port=993,
        smtp_server="smtp.example.invalid",
        smtp_port=465,
        ssl=True,
    )

    def __init__(self):
        self.smtp_connections = {}
        self.imap_connections = {}
        self.poll_tasks = {}
        self._is_running = True
        self.logger = logging.getLogger("email.test.poll")


def test_smtp_login_failure_cleanup_logs_and_reraises(monkeypatch, caplog):
    """断线：登录失败后清理连接也失败时 debug 留痕，原始异常继续上抛。"""

    class _BrokenSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def login(self, user, password):
            raise smtplib.SMTPAuthenticationError(535, b"stub auth failed")

        def close(self):
            raise OSError("stub close broken")

    monkeypatch.setattr(Core.smtplib, "SMTP_SSL", _BrokenSMTP)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(smtplib.SMTPAuthenticationError):
            EmailAdapter._open_smtp(
                "smtp.example.invalid", 465, True, 7, "bot@example.invalid", "stub-token"
            )
    assert any("登录失败后关闭 SMTP 连接失败" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_poll_timeout_soft_retry_with_caplog(monkeypatch, caplog):
    """超时：轮询连接超时记 warning、按间隔重试，任务不退出。"""
    adapter = _HarnessAdapter()
    attempts = []

    async def failing_connect(account_id):
        attempts.append(account_id)
        raise TimeoutError("stub connect timeout")

    adapter._connect_imap = failing_connect
    with caplog.at_level(logging.DEBUG):
        task = asyncio.create_task(adapter._poll_emails("default"))
        await asyncio.sleep(0.06)
        assert not task.done()
        assert len(attempts) >= 2
        adapter._is_running = False
        await asyncio.wait_for(task, timeout=1)

    assert any(
        r.levelno == logging.WARNING
        and ("stub connect timeout" in r.message or "轮询" in r.message)
        for r in caplog.records
    )
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)


@pytest.mark.asyncio
async def test_bad_raw_email_degrades_without_crash(monkeypatch, caplog):
    """坏响应：非法 RFC822 字节与畸形 fetch 结构不崩溃，事件软降级或跳过。"""
    adapter = _HarnessAdapter()
    emit = AsyncMock()
    monkeypatch.setattr(Core.adapter_mgr, "emit", emit)

    class _BadIMAP:
        def __init__(self):
            self.calls = 0

        def noop(self):
            pass

        def search(self, charset, criteria):
            return "OK", [b"1 2"]

        def fetch(self, num, spec):
            if num == b"1":
                return "OK", [(b"1 (RFC822 {7}", b"\x00\x01garbage")]
            # 畸形结构：data[0] 非 tuple，应跳过
            return "OK", [b"not-a-tuple"]

        def logout(self):
            pass

    adapter.imap_connections["default"] = _BadIMAP()
    with caplog.at_level(logging.DEBUG):
        task = asyncio.create_task(adapter._poll_emails("default"))
        await asyncio.sleep(0.05)
        adapter._is_running = False
        await asyncio.wait_for(task, timeout=1)

    assert not any(r.levelno >= logging.ERROR for r in caplog.records)
    assert emit.await_count >= 1
    event = emit.await_args.args[0]
    assert event["type"] == "message"
    assert event["detail_type"] == "private"


def test_quit_and_logout_failure_log_debug(caplog):
    """清理路径：SMTP quit / IMAP logout 失败 debug 留痕且不抛出。"""

    class _BrokenSMTP:
        def quit(self):
            raise OSError("stub quit broken")

    class _BrokenIMAP:
        def logout(self):
            raise OSError("stub logout broken")

    with caplog.at_level(logging.DEBUG):
        EmailAdapter._quit_smtp(_BrokenSMTP())
        EmailAdapter._logout_imap(_BrokenIMAP())
    assert any("关闭 SMTP 连接失败" in r.message for r in caplog.records)
    assert any("关闭 IMAP 连接失败" in r.message for r in caplog.records)