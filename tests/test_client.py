# 测试：只读客户端。用注入的 fetch 和假 aiohttp，不连真实网络。

import asyncio
import unittest
from unittest.mock import patch

from astrbot_plugin_codex_reset.data import client as client_module
from astrbot_plugin_codex_reset.data.client import ResetClient


class FakeTimeout:
    """替身：记下 aiohttp 的总超时。"""

    def __init__(self, total: int) -> None:
        self.total = total


class FakeResponse:
    """替身：返回一份固定的 200 响应。"""

    status = 200
    headers = {"Cache-Control": "max-age=60"}

    async def text(self) -> str:
        """返回空事件列表，避免测试解析出错。"""
        return '{"events": []}'

    async def __aenter__(self):
        """支持 async with。"""
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        """退出时不吞异常。"""
        return False


class FakeSession:
    """替身：记下 ClientSession 参数和 get 参数。"""

    def __init__(self, timeout: FakeTimeout, trust_env: bool) -> None:
        self.timeout = timeout
        self.trust_env = trust_env
        self.request = {}
        self.response = FakeResponse()

    async def __aenter__(self):
        """支持 async with。"""
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        """退出时不吞异常。"""
        return False

    def get(self, url: str, headers: dict, proxy):
        """记下请求参数并返回固定响应。"""
        self.request = {"url": url, "headers": headers, "proxy": proxy}
        return self.response


class FakeAiohttp:
    """替身：按真实调用形态提供 ClientTimeout 和 ClientSession。"""

    ClientTimeout = FakeTimeout

    def __init__(self) -> None:
        self.sessions = []

    def ClientSession(self, timeout: FakeTimeout, trust_env: bool) -> FakeSession:
        """建一个替身会话并留档。"""
        session = FakeSession(timeout, trust_env)
        self.sessions.append(session)
        return session


async def fake_fetch(path: str, user_agent: str, timeout_seconds: int) -> tuple:
    """注入的 fetch：时间线和预测都返回成功响应。"""
    # 时间线给一条已宣布事件，用来确认两个接口确实都拉了
    if path == "/api/timeline":
        return (
            200,
            {"events": [{"id": "1", "group": "reset", "announcement_state": "announced"}]},
            60,
            0,
            "",
        )
    return (
        200,
        {
            "last_reset_at": "2026-09-26T18:17:54.000Z",
            "probabilities": {"rounded_24h": 12, "rounded_48h": 20},
        },
        60,
        0,
        "",
    )


class ResetClientTest(unittest.TestCase):
    """fetch 注入、代理选择和超时的传递。"""

    def test_load_uses_fetch(self):
        """两个接口都走注入的 fetch，不导入 aiohttp。"""
        calls = []
        original = fake_fetch

        async def recording_fetch(path, user_agent, timeout_seconds):
            """记下调用参数，再交给固定的成功响应。"""
            calls.append((path, user_agent, timeout_seconds))
            return await original(path, user_agent, timeout_seconds)

        loaded = asyncio.run(
            ResetClient("test-agent", 40, fetch=recording_fetch).load()
        )
        self.assertEqual(loaded.error, "")
        self.assertEqual(len(loaded.events), 1)
        self.assertEqual(loaded.forecast.last_reset_at, "2026-09-26T18:17:54.000Z")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][2], 40)

    def test_timeline_failure_stays_invalid(self):
        """时间线失败时整轮无效，不拿预测假装成功。"""

        async def failing_fetch(path, user_agent, timeout_seconds):
            """时间线超时，预测正常。"""
            # 只有时间线失败，验证整轮被作废
            if path == "/api/timeline":
                return 0, None, 0, 0, "请求超时"
            return 200, {"last_reset_at": "2026-09-26T18:17:54.000Z"}, 0, 0, ""

        loaded = asyncio.run(ResetClient("test-agent", 40, fetch=failing_fetch).load())
        self.assertEqual(loaded.error, "请求超时")
        self.assertIsNone(loaded.events)

    def test_empty_proxy_uses_environment(self):
        """代理留空时开启 trust_env，让 aiohttp 读全局环境变量。"""
        fake = FakeAiohttp()
        with patch.object(client_module, "_aiohttp", return_value=fake):
            result = asyncio.run(
                ResetClient("test-agent", 40, proxy="")._get_aiohttp("/api/timeline")
            )
        self.assertEqual(result[0], 200)
        self.assertTrue(fake.sessions[0].trust_env)
        self.assertIsNone(fake.sessions[0].request["proxy"])
        self.assertEqual(fake.sessions[0].timeout.total, 40)

    def test_explicit_proxy_wins(self):
        """插件配了代理时显式使用它，不再读全局环境变量。"""
        fake = FakeAiohttp()
        with patch.object(client_module, "_aiohttp", return_value=fake):
            result = asyncio.run(
                ResetClient(
                    "test-agent", 40, proxy="http://proxy.example:8080"
                )._get_aiohttp("/api/timeline")
            )
        self.assertEqual(result[0], 200)
        self.assertFalse(fake.sessions[0].trust_env)
        self.assertEqual(
            fake.sessions[0].request["proxy"], "http://proxy.example:8080"
        )


if __name__ == "__main__":
    unittest.main()
