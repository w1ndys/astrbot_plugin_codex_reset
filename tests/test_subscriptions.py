# 临时 SQLite 验证旧表归档、开关通知和完整会话隔离。
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from astrbot_plugin_codex_reset.business.subscriptions import remove, save
from astrbot_plugin_codex_reset.data.seen_store import SeenStore
from astrbot_plugin_codex_reset.data.subscription_store import (
    init_subscriptions,
    list_subscriptions,
)
from astrbot_plugin_codex_reset.entity.record import SeenState


class SubscriptionTest(unittest.IsolatedAsyncioTestCase):
    """每个场景使用单独的磁盘数据库，模拟真实重启。"""

    def setUp(self):
        """只准备目录，各用例自行选择新库或旧库。"""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "codex_reset.db"

    def legacy(self, rows):
        """按旧版结构写入群号、备注、开关和曾经观察到的会话。"""
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute(
                "CREATE TABLE monitor_group (group_id TEXT PRIMARY KEY, remark TEXT NOT NULL, "
                "enabled INTEGER NOT NULL, umo TEXT NOT NULL)"
            )
            conn.executemany("INSERT INTO monitor_group VALUES (?, ?, ?, ?)", rows)

    async def test_upgrade_keeps_state_and_does_not_resurrect_deleted_rows(self):
        """已有消息来源也用群号迁移，旧基线、备注、开关均保留。"""
        self.legacy([("12345", "备注", 1, "napcat:GroupMessage:9_12345"), ("67890", "", 0, "")])
        await SeenStore(self.path).save(SeenState("id", "announced", "reset"))
        init_subscriptions(self.path)
        first, second = list_subscriptions(self.path)
        self.assertEqual((first.session, first.remark), ("snowluma:GroupMessage:12345", "备注"))
        self.assertEqual((second.session, second.enabled), ("snowluma:GroupMessage:67890", False))
        self.assertEqual(list_subscriptions(self.path, True), [first])
        self.assertEqual(vars(SeenStore(self.path).get()), vars(SeenState("id", "announced", "reset")))
        await remove(self.path, {"id": first.id})
        init_subscriptions(self.path)
        self.assertEqual(list_subscriptions(self.path), [second])

    async def test_mixed_tables_preserve_existing_target(self):
        """已配置的同名目标优先，旧行可在归档中复查。"""
        init_subscriptions(self.path)
        payload = {"session": "snowluma:GroupMessage:12345", "enabled": False}
        await save(self.path, payload, editing=False)
        self.legacy([("12345", "旧备注", 1, "")])
        init_subscriptions(self.path)
        self.assertEqual(list_subscriptions(self.path, True), [])
        with closing(sqlite3.connect(self.path)) as conn:
            row = conn.execute("SELECT remark FROM monitor_group_legacy").fetchone()
            self.assertEqual(row[0], "旧备注")

    def test_invalid_legacy_row_rolls_back_and_can_retry(self):
        """迁移中断保留旧表，修复数据后可整批重跑。"""
        self.legacy([("12345", "", 1, ""), ("bad", "", 0, "")])
        with self.assertRaises(ValueError):
            init_subscriptions(self.path)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM monitor_group").fetchone()[0], 2)
            names = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            self.assertNotIn(("subscriptions",), names)
            conn.execute("UPDATE monitor_group SET group_id='67890' WHERE group_id='bad'")
        init_subscriptions(self.path)
        self.assertEqual(len(list_subscriptions(self.path)), 2)

    async def test_identical_group_numbers_are_independent(self):
        """同群不同实例可分别启停；改备注静默，关闭通知仍能投递。"""
        init_subscriptions(self.path)
        self.assertEqual(list_subscriptions(self.path), [])
        left = "snowluma:GroupMessage:12345"
        right = "other:GroupMessage:12345"
        for session in (left, right):
            target, text = await save(self.path, {"session": session}, editing=False)
            self.assertEqual(target, session)
            self.assertIn("已开启", text)
        init_subscriptions(self.path)
        first, second = list_subscriptions(self.path)
        edit = {"id": first.id, "session": left, "enabled": True, "remark": "更新"}
        self.assertEqual(await save(self.path, edit, editing=True), (left, ""))
        edit["enabled"] = False
        target, text = await save(self.path, edit, editing=True)
        self.assertEqual(target, left)
        self.assertIn("已关闭", text)
        self.assertEqual(list_subscriptions(self.path, True), [second])
        await remove(self.path, {"id": first.id})
        self.assertEqual(list_subscriptions(self.path), [second])
        with self.assertRaises(ValueError):
            await remove(self.path, {"id": first.id})

    async def test_invalid_or_duplicate_target_does_not_overwrite(self):
        """私聊、其他会话可保存；重复地址、裸群号和非法字段都拒绝。"""
        init_subscriptions(self.path)
        private = "work:tenant:FriendMessage:user:42"
        other = "bot:OtherMessage:room"
        for session in (private, other):
            await save(self.path, {"session": session, "enabled": False}, editing=False)
        before = list_subscriptions(self.path)
        for payload in ({"session": private}, {"session": "12345"}, {"group_id": "12345"},
                        {"session": "a:GroupMessage:1", "remark": "x" * 41},
                        {"session": "a:GroupMessage:1", "enabled": "false"}):
            with self.assertRaises((TypeError, ValueError)):
                await save(self.path, payload, editing=False)
        edit = {"id": before[0].id, "session": other, "enabled": True}
        with self.assertRaises(ValueError):
            await save(self.path, edit, editing=True)
        self.assertEqual(list_subscriptions(self.path), before)
        edit["session"] = "new:FriendMessage:42"
        target, text = await save(self.path, edit, editing=True)
        self.assertEqual(target, edit["session"])
        self.assertIn("已开启", text)
