"""SMTP/IMAP 阻塞调用线程收口、超时不挂死与失败软降级（离线桩，无真实网络/凭据）。"""

import asyncio
import threading
from email.mime.text import MIMEText
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import AsyncMock

import pytest

from EmailAdapter import Core
from EmailAdapter.Core import EmailAdapter


class _RecordingLogger:
    """记录 warning/error 的日志桩。"""

    def __init__(self):
        self.warnings = []
        self.errors = []

    def debug(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        self.warnings.append(args[0] if args else kwargs)

    def error(self, *args, **kwargs):
        self.errors.append(args[0] if args else kwargs)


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
    """绕过框架配置加载的测试适配器。"""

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
    logger = _RecordingLogger()

    def __init__(self):
        self.smtp_connections = {}
        self.imap_connections = {}
        self.poll_tasks = {}
        self._is_running = True
        self.logger = _RecordingLogger()


def _in_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


class _FakeIMAP:
    """离线 IMAP 桩：记录各阻塞调用所在线程与构造参数。"""

    def __init__(self, host="", port=0, ssl_context=None, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.constructed_in_main = _in_main_thread()
        self.thread_flags = []

    def login(self, user, password):
        self.thread_flags.append(_in_main_thread())

    def select(self, mailbox):
        self.thread_flags.append(_in_main_thread())

    def noop(self):
        self.thread_flags.append(_in_main_thread())

    def search(self, charset, criteria):
        self.thread_flags.append(_in_main_thread())
        return "OK", [b""]

    def fetch(self, num, spec):
        self.thread_flags.append(_in_main_thread())
        return "OK", [(b"1 (RFC822 {4}", b"raw!")]

    def logout(self):
        self.thread_flags.append(_in_main_thread())


class _FakeSMTP:
    """离线 SMTP 桩：记录各阻塞调用所在线程与构造参数。"""

    def __init__(self, host="", port=0, timeout=None, context=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.constructed_in_main = _in_main_thread()
        self.thread_flags = []

    def login(self, user, password):
        self.thread_flags.append(_in_main_thread())

    def send_message(self, msg):
        self.thread_flags.append(_in_main_thread())
        return {}

    def quit(self):
        self.thread_flags.append(_in_main_thread())

    def close(self):
        self.thread_flags.append(_in_main_thread())


@pytest.mark.asyncio
async def test_imap_connect_runs_in_worker_thread_with_explicit_timeout(monkeypatch):
    """IMAP 连接/登录/选箱全部在线程池执行，并显式传入连接超时。"""
    adapter = _HarnessAdapter()
    monkeypatch.setattr(Core.imaplib, "IMAP4_SSL", _FakeIMAP)

    await adapter._connect_imap("default")

    imap = adapter.imap_connections["default"]
    assert imap.timeout == _ACCOUNT.timeout
    assert imap.constructed_in_main is False
    assert imap.thread_flags == [False, False]


@pytest.mark.asyncio
async def test_smtp_send_runs_in_worker_thread(monkeypatch):
    """SMTP 连接、登录与发送全部在线程池执行。"""
    adapter = _HarnessAdapter()
    monkeypatch.setattr(Core.smtplib, "SMTP_SSL", _FakeSMTP)

    await adapter._connect_smtp("default")
    smtp = adapter.smtp_connections["default"]
    msg = MIMEText("hello")
    msg["Message-ID"] = "<stub@example.invalid>"
    result = await adapter._send_email("default", msg)

    assert result["success"] is True
    assert smtp.timeout == _ACCOUNT.timeout
    assert smtp.constructed_in_main is False
    assert smtp.thread_flags == [False, False]


@pytest.mark.asyncio
async def test_poll_reads_run_in_worker_thread_without_blocking_loop(monkeypatch):
    """IMAP 轮询读写走线程池：读操作不在主线程，且阻塞期间事件循环仍可调度。"""
    adapter = _HarnessAdapter()
    entered = threading.Event()
    release = threading.Event()

    class _SlowIMAP(_FakeIMAP):
        def search(self, charset, criteria):
            self.thread_flags.append(_in_main_thread())
            entered.set()
            release.wait(5)
            return "OK", [b""]

    imap = _SlowIMAP()
    adapter.imap_connections["default"] = imap
    monkeypatch.setattr(Core.adapter_mgr, "emit", AsyncMock())

    async def probe() -> bool:
        # 等待工作线程进入阻塞读；此时事件循环若被同步调用阻塞则无法在超时内返回
        await asyncio.to_thread(entered.wait, 2)
        return not release.is_set()

    task = asyncio.create_task(adapter._poll_emails("default"))
    try:
        assert await asyncio.wait_for(probe(), timeout=1) is True
    finally:
        release.set()

    await asyncio.sleep(0.05)
    adapter._is_running = False
    await asyncio.wait_for(task, timeout=2)

    assert imap.thread_flags and set(imap.thread_flags) == {False}


@pytest.mark.asyncio
async def test_poll_timeout_degrades_softly_and_keeps_retrying(monkeypatch):
    """连接超时按轮询间隔软降级重试：记 warning、不抛出不崩、任务持续存活。"""
    adapter = _HarnessAdapter()
    attempts = []

    async def failing_connect(account_id):
        attempts.append(account_id)
        raise TimeoutError("stub connect timeout")

    adapter._connect_imap = failing_connect

    task = asyncio.create_task(adapter._poll_emails("default"))
    await asyncio.sleep(0.06)

    assert not task.done()
    assert len(attempts) >= 2
    assert adapter.logger.warnings
    assert not adapter.logger.errors

    adapter._is_running = False
    await asyncio.wait_for(task, timeout=1)


@pytest.mark.asyncio
async def test_poll_recovers_after_failure(monkeypatch):
    """失败后下一次轮询自动重连成功并恢复取信，不残留坏连接。"""
    adapter = _HarnessAdapter()
    monkeypatch.setattr(Core.adapter_mgr, "emit", AsyncMock())
    monkeypatch.setattr(Core.imaplib, "IMAP4_SSL", _FakeIMAP)

    class _BrokenIMAP(_FakeIMAP):
        def noop(self):
            raise OSError("stub broken pipe")

    broken = _BrokenIMAP()
    adapter.imap_connections["default"] = broken

    task = asyncio.create_task(adapter._poll_emails("default"))
    await asyncio.sleep(0.05)

    assert not task.done()
    assert adapter.logger.warnings
    # 坏连接已丢弃并按轮询节奏重连出新连接
    reconnected = adapter.imap_connections.get("default")
    assert reconnected is not None and reconnected is not broken

    adapter._is_running = False
    await asyncio.wait_for(task, timeout=1)
    assert broken.thread_flags and set(broken.thread_flags) == {False}
