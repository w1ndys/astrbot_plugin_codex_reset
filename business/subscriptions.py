# 业务层：校验完整会话、保存订阅，按开关变化决定确认通知。
import asyncio
import sqlite3
from pathlib import Path

from ..data.subscription_store import delete_subscription, save_subscription
from ..entity.constants import REMARK_MAX_LEN
from .session import parse_session
from .text import format_disabled, format_enabled


def _read_id(payload: dict) -> int:
    """更新和删除必须有有效行号，避免把编辑误当成新增。"""
    value = payload.get("id")
    # 布尔值在 Python 里也是整数，不能误操作第 1 行。
    if type(value) is not int or value < 1:
        raise ValueError("订阅 ID 无效")
    return value


async def save(db_path: Path, payload: dict, *, editing: bool) -> tuple[str, str]:
    """返回通知目标和文案，保存失败时不通知任何会话。"""
    # 页面只发送对象，拒绝旧版裸群号请求。
    if not isinstance(payload, dict):
        raise TypeError("请求体必须是 JSON 对象")
    sub_id = _read_id(payload) if editing else None
    session = str(parse_session(payload.get("session", "")))
    remark = payload.get("remark", "")
    enabled = payload.get("enabled", None if editing else True)
    # 非法备注和开关不能覆盖原配置。
    if not isinstance(remark, str) or len(remark.strip()) > REMARK_MAX_LEN:
        raise ValueError("备注必须是 40 字以内的字符串")
    if not isinstance(enabled, bool):
        raise TypeError("请指定是否启用订阅")
    try:
        old = await asyncio.to_thread(
            save_subscription, db_path, sub_id, session, remark.strip(), enabled
        )
    except sqlite3.IntegrityError as exc:
        # 同一个完整会话只允许订阅一次。
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise ValueError("这个会话已在订阅列表中") from exc
        raise
    # 新目标只在开启时通知，不能把旧目标的关闭消息发给它。
    if enabled and (old is None or not old.enabled or old.session != session):
        return session, format_enabled()
    # 关闭通知发给原先开启的会话，单改备注不发消息。
    if old and old.enabled and not enabled:
        return old.session, format_disabled()
    return session, ""


async def remove(db_path: Path, payload: dict) -> None:
    """删除指定订阅，不发送开关通知。"""
    # 请求体错误时不进数据库。
    if not isinstance(payload, dict):
        raise TypeError("请求体必须是 JSON 对象")
    deleted = await asyncio.to_thread(delete_subscription, db_path, _read_id(payload))
    # 重复删除时提示刷新。
    if not deleted:
        raise ValueError("订阅不存在")
