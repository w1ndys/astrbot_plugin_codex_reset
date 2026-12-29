# 入口层：注册订阅接口，按完整会话 ID 发送重置与开关通知。
import asyncio
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.api.star import Context, Star, StarTools
from astrbot.api.web import error_response, json_response, request

from .business.poll import run_once, status_payload
from .business.session import parse_session, resolve_display_name, to_message_session
from .business.settings import (
    poll_seconds,
    proxy,
    timeout_seconds,
    user_agent,
)
from .business.subscriptions import remove, save
from .data.client import ResetClient
from .data.seen_store import SeenStore
from .data.subscription_store import init_subscriptions, list_subscriptions
from .entity.constants import DB_FILE_NAME, PLUGIN_NAME
from .entity.record import MonitorStatus


class CodexResetPlugin(Star):
    """轮询 Codex 重置来源，推送到 WebUI 里开启的会话。"""

    def __init__(self, context: Context, config=None) -> None:
        super().__init__(context)
        self.config = config
        db_path = Path(StarTools.get_data_dir(PLUGIN_NAME)) / DB_FILE_NAME
        self.db_path = db_path
        init_subscriptions(db_path)
        self.seen = SeenStore(db_path)
        self.status = MonitorStatus()
        self._task = asyncio.create_task(self._poll_loop())
        self._register_pages()
        logger.info("[codex_reset] 业务库已载入：%s", db_path)

    def _register_pages(self) -> None:
        """注册页面用的增删改查和状态接口。路由必须带插件名前缀。"""
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/subscriptions",
            self.page_list_subscriptions,
            ["GET"],
            "列出会话订阅",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/subscriptions",
            self.page_add_subscription,
            ["POST"],
            "新增会话订阅",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/subscriptions/update",
            self.page_update_subscription,
            ["POST"],
            "修改会话订阅",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/subscriptions/delete",
            self.page_delete_subscription,
            ["POST"],
            "删除会话订阅",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/status",
            self.page_status,
            ["GET"],
            "查看轮询状态",
        )

    async def terminate(self) -> None:
        """卸载时停掉轮询，避免插件重载后两轮一起打来源。"""
        # 还没建任务就不用取消
        if self._task is None:
            return
        self._task.cancel()

    def _client(self) -> ResetClient:
        """按当前配置建一个只读客户端。代理留空时跟随全局。"""
        return ResetClient(
            user_agent(self.config),
            timeout_seconds(self.config),
            proxy=proxy(self.config),
        )

    async def _poll_loop(self) -> None:
        """按来源允许的间隔轮询。取消任务时退出。"""
        while True:
            wait = await self._tick()
            await asyncio.sleep(wait)

    async def _tick(self) -> int:
        """跑一轮。异常只记日志，下一分钟再试，不把任务打崩。"""
        try:
            messages, wait = await run_once(
                self._client(),
                self.seen,
                self.status,
                poll_seconds(self.config),
            )
        except Exception as exc:
            logger.warning("[codex_reset] 轮询异常：%s", type(exc).__name__)
            self.status.note_error("", "轮询异常：" + type(exc).__name__)
            return poll_seconds(self.config)
        # 有新重置才推，没有消息就只是更新了基线或什么都没变
        if messages:
            await self._push_all(messages)
        return wait

    async def _push_all(self, messages: list) -> None:
        """只向已开启的完整会话广播，单个目标失败不影响其余目标。"""
        targets = await asyncio.to_thread(list_subscriptions, self.db_path, True)
        for row in targets:
            for text in messages:
                await self._send(row.session, text)

    async def _send(self, session: str, text: str) -> bool:
        """通过宿主会话对象发送，避免含冒号的实例 ID 被重新拆分。"""
        try:
            target = to_message_session(parse_session(session))
            ok = await self.context.send_message(target, MessageChain().message(text))
            # 宿主找不到目标实例时也可能直接返回 False。
            if not ok:
                logger.warning("[codex_reset] 会话 %s 推送失败", session)
            return bool(ok)
        except Exception as exc:
            # 适配器异常可能含凭据，只记录异常类型。
            logger.warning("[codex_reset] 会话 %s 推送异常：%s", session, type(exc).__name__)
            return False

    async def page_list_subscriptions(self):
        """会话名称取宿主别名，不覆盖管理员填的备注。"""
        rows = await asyncio.to_thread(list_subscriptions, self.db_path)
        names = await self._load_session_names([row.session for row in rows])
        items = []
        for row in rows:
            items.append({
                "id": row.id,
                "session": row.session,
                "display_name": names[row.session],
                "remark": row.remark,
                "enabled": row.enabled,
            })
        return json_response({"subscriptions": items})

    async def _load_session_names(self, sessions: list[str]) -> dict[str, str]:
        """批量读取 AstrBot 的 UMO 别名；不可用时全部回退到会话 ID。"""
        names = {session: session for session in sessions}
        # 没有订阅时不需要查询宿主数据库
        if not sessions:
            return names
        try:
            aliases = await self.context.get_db().get_umo_aliases(sessions)
        except Exception:
            # 名称只用于展示，读取失败不能阻断订阅管理页
            logger.warning("读取会话展示名失败，回退到完整会话 ID")
            return names
        for alias in aliases:
            names[alias.umo] = resolve_display_name(
                alias.umo,
                alias.user_alias,
                alias.auto_name,
            )
        return names

    async def page_add_subscription(self):
        """在页面新增订阅。"""
        return await self._save_subscription(editing=False)

    async def page_update_subscription(self):
        """在页面修改目标、备注或开关。"""
        return await self._save_subscription(editing=True)

    async def _save_subscription(self, *, editing: bool):
        """保存成功后按需发送确认，发送失败不回滚用户设置。"""
        payload = await request.json(default={})
        try:
            session, text = await save(self.db_path, payload, editing=editing)
        except (TypeError, ValueError) as exc:
            return error_response(str(exc), status_code=400)
        notice = ""
        # 只改备注不发消息。宿主不能投递时要明确告诉操作者。
        if text and not await self._send(session, text):
            notice = "订阅已保存，但通知发送失败，请检查会话 ID 和平台连接。"
        return json_response({"notice": notice})

    async def page_delete_subscription(self):
        """删除页面指定的订阅。"""
        try:
            await remove(self.db_path, await request.json(default={}))
        except (TypeError, ValueError) as exc:
            return error_response(str(exc), status_code=400)
        return json_response({"deleted": True})

    async def page_status(self):
        """页面看最近一轮轮询。不额外打来源，避免突破每分钟 1 次。"""
        return json_response(status_payload(self.seen, self.status, None))
