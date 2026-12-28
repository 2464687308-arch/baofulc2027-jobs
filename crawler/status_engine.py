"""投递状态机与北京时间 (UTC+8) 截止时间计算引擎。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from crawler.config import CLOSING_SOON_DAYS

BEIJING_TZ = timezone(timedelta(hours=8))

VALID_STATUSES = ("open", "closing_soon", "upcoming", "closed", "unknown")
VALID_DEADLINE_TYPES = ("exact", "rolling", "batch")
VALID_APPLY_METHODS = ("online", "email", "wechat", "notice_only")


def now_beijing() -> datetime:
    return datetime.now(BEIJING_TZ)


def parse_beijing_dt(value: Optional[str]) -> Optional[datetime]:
    """解析 ISO8601 或常见中文日期字符串为北京时间 datetime。"""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None

    # 统一分隔符与常见格式
    normalized = text.replace("/", "-").replace("年", "-").replace("月", "-").replace("日", " ")
    normalized = " ".join(normalized.replace("Z", "+00:00").split())

    # 处理仅有日期 YYYY-M-D 的情况，默认当天 23:59:59 截止
    if " " not in normalized and "T" not in normalized and normalized.count("-") == 2:
        try:
            dt = datetime.strptime(normalized, "%Y-%m-%d")
            return dt.replace(hour=23, minute=59, second=59, tzinfo=BEIJING_TZ)
        except ValueError:
            pass

    # 处理 YYYY-MM-DD HH:MM
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.strptime(normalized, fmt)
            return dt.replace(tzinfo=BEIJING_TZ)
        except ValueError:
            continue

    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=BEIJING_TZ)
        return dt.astimezone(BEIJING_TZ)
    except ValueError:
        return None


def compute_apply_status(
    apply_start_at: Optional[str],
    deadline_at: Optional[str],
    deadline_type: str = "exact",
    current_status: Optional[str] = None,
    closed_reason: str = "",
    now: Optional[datetime] = None,
    closing_soon_days: int = CLOSING_SOON_DAYS,
) -> Tuple[str, str]:
    """根据当前北京时间计算实时投递状态及简短说明。

    返回: (status, reason)
      - upcoming: 尚未开启网申
      - open: 当前可投递
      - closing_soon: 距离截止 <= closing_soon_days 天
      - closed: 已截止或已被巡检标记关闭
      - unknown: 无截止时间且无法确认
    """
    ref_now = now or now_beijing()

    # 若链接巡检已明确标记关闭，直接维持 closed
    if closed_reason:
        return "closed", closed_reason
    if current_status == "closed" and not deadline_at:
        return "closed", "手动或巡检标记已关闭"

    start_dt = parse_beijing_dt(apply_start_at)
    end_dt = parse_beijing_dt(deadline_at)

    if start_dt and ref_now < start_dt:
        return "upcoming", ""

    if end_dt:
        if ref_now > end_dt:
            return "closed", "已过截止时间"
        remaining = end_dt - ref_now
        if remaining <= timedelta(days=closing_soon_days):
            return "closing_soon", ""
        return "open", ""

    if deadline_type in ("rolling", "batch"):
        return "open", ""

    if current_status in VALID_STATUSES:
        return current_status, ""

    return "unknown", ""
