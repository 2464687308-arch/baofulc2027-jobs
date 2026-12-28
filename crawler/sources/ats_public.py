"""公开 ATS 官方接口适配器（Greenhouse / Lever 官方公开 JSON API）。

适合稳定采集外企、AI 独角兽与出海科技公司的校招 / 实习岗位（如 New Grad / Intern / Campus）。
"""

from __future__ import annotations

import json
import urllib.request
from typing import List

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord

_CAMPUS_KEYWORDS = (
    "campus", "new grad", "graduate", "university", "intern", "internship",
    "校招", "应届", "实习", "2027", "2028",
)

_CS_TITLE_KEYWORDS = (
    "software", "engineer", "developer", "backend", "frontend", "full stack",
    "algorithm", "machine learning", "ai", "data", "security", "sre", "devops",
    "embedded", "firmware", "qa", "test", "research", "研发", "算法", "开发", "测试", "安全",
)


def _matches_filters(text: str, location: str, location_keywords: List[str]) -> bool:
    low = text.lower()
    is_campus = any(k in low for k in _CAMPUS_KEYWORDS)
    is_cs = any(k in low for k in _CS_TITLE_KEYWORDS)
    if not (is_campus and is_cs):
        return False
    if location_keywords:
        loc_low = location.lower()
        return any(lk.lower() in loc_low for lk in location_keywords)
    return True


def fetch_greenhouse_jobs(source_cfg: dict) -> List[JobRecord]:
    board_token = source_cfg.get("board_token", "").strip()
    if not board_token:
        return []
    company_name = source_cfg.get("company_name") or board_token
    employer_type = source_cfg.get("employer_type", "foreign")
    default_batch = source_cfg.get("default_batch", "2027春招")
    location_keywords = list(source_cfg.get("location_keywords") or [])
    limit = int(source_cfg.get("limit", 30))

    url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs"
    req = urllib.request.Request(url, headers={"User-Agent": "Baofulc2027-JobCrawler/1.0"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    jobs: List[JobRecord] = []
    for item in data.get("jobs", []):
        title = (item.get("title") or "").strip()
        loc_name = ((item.get("location") or {}).get("name") or "").strip()
        apply_url = (item.get("absolute_url") or "").strip()
        if not title or not apply_url:
            continue
        if not _matches_filters(title, loc_name, location_keywords):
            continue
        batch = "2028暑期实习" if "intern" in title.lower() or "实习" in title else default_batch
        jobs.append(
            JobRecord(
                company_name=company_name,
                employer_type=employer_type,
                title=title,
                batch=batch,
                locations=[loc_name] if loc_name else [],
                apply_method="online",
                apply_url=apply_url,
                source_url=apply_url,
                deadline_type="rolling",
                summary=f"{company_name} 官方 Greenhouse 校招/实习直招岗位，工作地点：{loc_name or '详见官网'}。",
                source_name=source_cfg.get("name", f"Greenhouse:{board_token}"),
                raw_text=f"{company_name} {title} {loc_name}",
            )
        )
        if len(jobs) >= limit:
            break
    return jobs


def fetch_lever_jobs(source_cfg: dict) -> List[JobRecord]:
    site_slug = source_cfg.get("site_slug", "").strip()
    if not site_slug:
        return []
    company_name = source_cfg.get("company_name") or site_slug
    employer_type = source_cfg.get("employer_type", "foreign")
    default_batch = source_cfg.get("default_batch", "2027春招")
    location_keywords = list(source_cfg.get("location_keywords") or [])
    limit = int(source_cfg.get("limit", 30))

    url = f"https://api.lever.co/v0/postings/{site_slug}?mode=json"
    req = urllib.request.Request(url, headers={"User-Agent": "Baofulc2027-JobCrawler/1.0"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        items = json.loads(resp.read().decode("utf-8"))

    jobs: List[JobRecord] = []
    for item in items if isinstance(items, list) else []:
        title = (item.get("text") or "").strip()
        cats = item.get("categories") or {}
        loc_name = (cats.get("location") or "").strip()
        apply_url = (item.get("hostedUrl") or item.get("applyUrl") or "").strip()
        if not title or not apply_url:
            continue
        if not _matches_filters(title, loc_name, location_keywords):
            continue
        batch = "2028暑期实习" if "intern" in title.lower() or "实习" in title else default_batch
        jobs.append(
            JobRecord(
                company_name=company_name,
                employer_type=employer_type,
                title=title,
                batch=batch,
                locations=[loc_name] if loc_name else [],
                apply_method="online",
                apply_url=apply_url,
                source_url=apply_url,
                deadline_type="rolling",
                summary=f"{company_name} 官方 Lever 校招/实习岗位（{cats.get('team') or '研发团队'}）。",
                source_name=source_cfg.get("name", f"Lever:{site_slug}"),
                raw_text=f"{company_name} {title} {loc_name} {item.get('descriptionPlain', '')[:800]}",
            )
        )
        if len(jobs) >= limit:
            break
    return jobs
