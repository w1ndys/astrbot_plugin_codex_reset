# 入口测试：模拟 AstrBot 的页面、别名和发送接口，不访问真实平台。
import logging
import sys
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from astrbot_plugin_codex_reset.data.subscription_store import init_subscriptions


class FakeChain:
    """模拟 MessageChain 的单条文本。"""

    def message(self, text):
        """直接保留文案，便于核对。"""
        return text


class PageTest(unittest.IsolatedAsyncioTestCase):
    """从页面新增到发送均使用同一个完整会话。"""

    def setUp(self):
        """仅给被测入口提供宿主依赖，退出测试时恢复模块表。"""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.request = SimpleNamespace(json=AsyncMock())
        web = SimpleNamespace(request=self.request, json_response=dict, error_response=self.error)
        modules = {
            "astrbot": SimpleNamespace(),
            "astrbot.api": SimpleNamespace(logger=logging.getLogger("test")),
            "astrbot.api.event": SimpleNamespace(MessageChain=FakeChain),
            "astrbot.api.star": SimpleNamespace(Context=object, Star=object, StarTools=object),
            "astrbot.api.web": web,
            "astrbot.api.platform": SimpleNamespace(MessageSession=self.session, MessageType=str),
        }
        self.enterContext(patch.dict(sys.modules, modules))
        plugin = import_module("astrbot_plugin_codex_reset.main").CodexResetPlugin
        self.plugin = plugin.__new__(plugin)
        self.plugin.db_path = Path(temp.name) / "codex_reset.db"
        init_subscriptions(self.plugin.db_path)
        self.aliases = AsyncMock(return_value=[])
        self.send = AsyncMock(return_value=True)
        self.plugin.context = SimpleNamespace(
            send_message=self.send,
            get_db=lambda: SimpleNamespace(get_umo_aliases=self.aliases),
        )

    @staticmethod
    def session(platform, kind, key):
        """分开记录三部分，以便检查平台名与会话中的冒号。"""
        return platform, kind, key

    @staticmethod
    def error(message, status_code):
        """把错误码和提示一起返回给断言。"""
        return {"message": message, "status": status_code}

    async def test_add_list_toggle_and_delete(self):
        """别名只用于展示，确认和重置均按完整会话发送。"""
        session = "work:tenant:FriendMessage:user:42"
        self.request.json.return_value = {"session": session, "remark": "手写"}
        self.assertEqual(await self.plugin.page_add_subscription(), {"notice": ""})
        self.assertEqual(self.send.await_args.args[0], ("work:tenant", "FriendMessage", "user:42"))
        self.aliases.return_value = [SimpleNamespace(umo=session, user_alias="别名", auto_name="用户")]
        row = (await self.plugin.page_list_subscriptions())["subscriptions"][0]
        self.assertEqual((row["display_name"], row["remark"], row["session"]), ("别名", "手写", session))
        self.request.json.return_value = {**row, "enabled": False}
        await self.plugin.page_update_subscription()
        self.assertIn("已关闭", self.send.await_args.args[1])
        await self.plugin._push_all(["重置"])
        self.assertEqual(self.send.await_count, 2)
        await self.plugin.page_delete_subscription()
        self.assertEqual((await self.plugin.page_list_subscriptions())["subscriptions"], [])

    async def test_no_platform_fallback_and_isolated_failure(self):
        """一条路由失败不改写会话，下一实例的同号群仍能收到通知。"""
        self.send.side_effect = [False, True, RuntimeError("offline"), True]
        for platform in ("a", "b"):
            self.request.json.return_value = {"session": platform + ":GroupMessage:12345"}
            result = await self.plugin.page_add_subscription()
            self.assertEqual(bool(result["notice"]), platform == "a")
        await self.plugin._push_all(["重置"])
        targets = [call.args[0] for call in self.send.await_args_list[2:]]
        self.assertEqual(targets, [("a", "GroupMessage", "12345"), ("b", "GroupMessage", "12345")])
        self.request.json.return_value = {"group_id": "12345"}
        self.assertEqual((await self.plugin.page_add_subscription())["status"], 400)
