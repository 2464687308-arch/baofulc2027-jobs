"""投递状态机与北京时间 (UTC+8) 截止时间计算引擎。"""

from __future__ import annotations

import re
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


def infer_batch(
    title: str = "",
    raw_text: str = "",
    published_at: Optional[str] = None,
    deadline_at: Optional[str] = None,
    fallback_batch: str = "2027校招",
) -> str:
    """根据原文显式标注及发布/截止时间准确推断招聘批次，避免误标春招/秋招。"""
    t = (title or "").strip()
    t_low = t.lower()
    full = f"{t} {(raw_text or '')[:400]}"
    full_low = full.lower()

    # 1. 优先识别实习类
    if "暑期实习" in full:
        if "2028" in full or "28届" in full:
            return "2028暑期实习"
        return "2027暑期实习"
    if ("实习" in t or "intern" in t_low) and not any(k in t for k in ("校招", "应届", "秋招", "春招")):
        return "2027/28实习"
    if fallback_batch == "2027/28实习":
        return "2027/28实习"

    # 2. 原文显式写明届别 + 季节/批次
    is_2026 = any(k in t for k in ("2026届", "26届"))
    year_prefix = "2026" if is_2026 else "2027"

    if "秋招补录" in full or ("秋招" in full and "补录" in full):
        return f"{year_prefix}秋招补录"
    if "春招提前批" in full or ("春招" in full and "提前批" in full):
        return f"{year_prefix}春招提前批"
    if "秋招提前批" in full or ("秋招" in full and "提前批" in full):
        return f"{year_prefix}秋招提前批"
    if "提前批" in full:
        return f"{year_prefix}提前批"
    if "春招" in full:
        return f"{year_prefix}春招"
    if "秋招" in full:
        return f"{year_prefix}秋招"

    # 3. 原文未写明季节时，按发布/截止时间客观推断（绝不把 2026 下半年截止岗位硬标春招）
    pub_dt = parse_beijing_dt(published_at)
    end_dt = parse_beijing_dt(deadline_at)

    if end_dt and end_dt.year == 2026:
        return f"{year_prefix}秋招"
    if pub_dt:
        if pub_dt.year == 2026 and pub_dt.month >= 7:
            # 2026下半年发布且在2027年1月前截止 -> 秋招；跨到2027年春夏 -> 通用2027校招
            if end_dt and (end_dt.year == 2026 or (end_dt.year == 2027 and end_dt.month <= 1)):
                return f"{year_prefix}秋招"
            return f"{year_prefix}校招"
        if pub_dt.year == 2027 and 1 <= pub_dt.month <= 6:
            return f"{year_prefix}春招"
        if pub_dt.year == 2027 and pub_dt.month >= 7:
            return "2028秋招"

    return fallback_batch or "2027校招"


EDUCATION_LABELS = {
    "bachelor": "本科+",
    "master": "硕士+",
    "phd": "博士+",
    "unknown": "",
}


_PHD_PREF_RE = re.compile(r"博士(?:研究生|学历|学位)?优先")


def _norm_degree_text(text: str) -> str:
    return re.sub(r"博士研究生", "博士", (text or "").lower())


def infer_education(title: str = "", raw_text: str = "", degree_hint: str = "") -> str:
    """根据岗位标题、要求原文和 ATS 学历字段推断最低学历要求：bachelor | master | phd。

    常规校园招聘未特别限定硕博的默认归为 bachelor（本科+）；
    对“博士研究生”“博士后”“（博士）”“博士提前批”等明确仅招博士的岗位准确识别为 phd。
    """
    title_norm = _norm_degree_text(title)
    has_non_phd_in_title = any(
        k in title_norm for k in ("本科", "本硕", "学士", "硕士", "硕博", "bachelor", "master")
    )
    if (
        title_norm
        and not has_non_phd_in_title
        and any(k in title_norm for k in ("博士", "博士后", "phd", "ph.d", "postdoc"))
    ):
        return "phd"

    raw_norm = _PHD_PREF_RE.sub("", _norm_degree_text((raw_text or "")[:600]))
    for src in (title_norm, raw_norm):
        if not src.strip():
            continue
        # 优先看最低门槛（如“本科及以上，硕士优先”最低门槛仍是本科+）
        if any(k in src for k in ("本科", "本硕", "学士", "bachelor", "undergraduate")):
            return "bachelor"
        if any(k in src for k in ("硕士", "硕博", "master")):
            return "master"
        if any(k in src for k in ("博士", "博士后", "phd", "ph.d", "postdoc")):
            return "phd"
        if "研究生" in src:
            return "master"

    hint_norm = _norm_degree_text(degree_hint)
    if hint_norm.strip():
        if any(k in hint_norm for k in ("本科", "本硕", "学士", "bachelor", "undergraduate")):
            return "bachelor"
        if any(k in hint_norm for k in ("硕士", "硕博", "研究生", "master")):
            return "master"
        if any(k in hint_norm for k in ("博士", "博士后", "phd", "ph.d", "postdoc")):
            return "phd"

    return "bachelor"


def is_phd_only(
    title: str = "",
    raw_text: str = "",
    degree_hint: str = "",
    education: str = "",
) -> bool:
    """判断岗位是否仅限博士/博士后投递。"""
    if (education or "").strip().lower() == "phd":
        return True
    return infer_education(title=title, raw_text=raw_text, degree_hint=degree_hint) == "phd"
