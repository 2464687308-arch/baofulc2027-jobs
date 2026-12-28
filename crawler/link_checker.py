"""投递链接保活与失效自动巡检模块。"""

from __future__ import annotations

import urllib.error
import urllib.request
from typing import Tuple

from crawler.config import HTTP_TIMEOUT_SECONDS

CLOSED_PAGE_KEYWORDS = (
    "职位已下线",
    "岗位已下线",
    "该职位已关闭",
    "招聘已结束",
    "报名已截止",
    "报名时间已过",
    "投递已截止",
    "该岗位停止招聘",
    "职位不存在",
    "job is no longer available",
    "position has been filled",
)


def check_url_availability(url: str, timeout: int = HTTP_TIMEOUT_SECONDS) -> Tuple[bool, str]:
    """探测目标投递链接是否依然有效。

    返回: (is_alive, closed_reason)
    注意：403 / 429 可能是反爬限制，不直接误判为已关闭。
    """
    if not url or not url.startswith(("http://", "https://")):
        return True, ""

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            if status in (404, 410):
                return False, f"页面返回 HTTP {status}（可能已下架）"
            content_type = resp.headers.get("Content-Type", "")
            if "text" in content_type or "html" in content_type or "json" in content_type:
                snippet = resp.read(65536).decode("utf-8", errors="ignore").lower()
                for kw in CLOSED_PAGE_KEYWORDS:
                    if kw.lower() in snippet:
                        return False, f"页面提示「{kw}」"
            return True, ""
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            return False, f"页面返回 HTTP {exc.code}（已失效）"
        # 403 / 429 / 503 常见于 Waf 或限流，保守维持原状态
        return True, ""
    except Exception:
        # 网络抖动不直接误杀岗位
        return True, ""
