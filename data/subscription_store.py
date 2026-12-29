# 数据层：订阅以完整会话 ID 唯一，旧群表只在首次升级时读取。
from contextlib import closing
from pathlib import Path

from ..entity.record import Subscription
from .db import connect


def init_subscriptions(db_path: Path) -> None:
    """建表与迁移在同一个事务里，失败后仍可用旧库重试。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session TEXT NOT NULL UNIQUE,
                remark TEXT NOT NULL,
                enabled INTEGER NOT NULL
            )"""
        )
        old = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='monitor_group'"
        ).fetchone()
        # 新装或已归档旧表时跳过，避免重启恢复已经删除的订阅。
        if old is None:
            return
        rows = conn.execute("SELECT group_id, remark, enabled FROM monitor_group")
        for group_id, remark, enabled in rows:
            # 旧表的 umo 是最后一条消息的来源，不能用它代替真实群号。
            if not group_id or not group_id.isdecimal():
                raise ValueError("旧监控群表存在无效群号，已回滚迁移")
            conn.execute(
                "INSERT INTO subscriptions(session, remark, enabled) VALUES (?, ?, ?) "
                "ON CONFLICT(session) DO NOTHING",
                (f"snowluma:GroupMessage:{group_id}", remark, enabled),
            )
        # 保留旧表便于核对，冲突时以现有完整会话的配置为准。
        conn.execute("ALTER TABLE monitor_group RENAME TO monitor_group_legacy")


def list_subscriptions(db_path: Path, only_enabled: bool = False) -> list[Subscription]:
    """页面取全部订阅，重置广播只取开启的订阅。"""
    sql = "SELECT id, session, remark, enabled FROM subscriptions"
    # 不向关闭的会话广播重置。
    if only_enabled:
        sql += " WHERE enabled = 1"
    with closing(connect(db_path)) as conn:
        rows = conn.execute(sql + " ORDER BY id").fetchall()
    return [Subscription(i, session, remark, bool(enabled)) for i, session, remark, enabled in rows]


def save_subscription(
    db_path: Path, sub_id: int | None, session: str, remark: str, enabled: bool
) -> Subscription | None:
    """按行号修改目标，返回旧值供业务层判断开关变化。新增时返回空。"""
    with closing(connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        # 新增不覆盖已有会话，唯一约束同时防住并发重复提交。
        if sub_id is None:
            conn.execute(
                "INSERT INTO subscriptions(session, remark, enabled) VALUES (?, ?, ?)",
                (session, remark, enabled),
            )
            return None
        old = conn.execute(
            "SELECT session, remark, enabled FROM subscriptions WHERE id = ?", (sub_id,)
        ).fetchone()
        # 另一个页面已经删除的记录不能重新创建。
        if old is None:
            raise ValueError("订阅不存在")
        conn.execute(
            "UPDATE subscriptions SET session = ?, remark = ?, enabled = ? WHERE id = ?",
            (session, remark, enabled, sub_id),
        )
        return Subscription(sub_id, old[0], old[1], bool(old[2]))


def delete_subscription(db_path: Path, sub_id: int) -> bool:
    """仅删除指定行，不影响其他实例的同号群。"""
    with closing(connect(db_path)) as conn, conn:
        return conn.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,)).rowcount == 1
