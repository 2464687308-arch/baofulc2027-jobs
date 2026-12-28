"""通用 JSON Feed / API 适配器（可对接公开 JSON 接口或开源校招汇总 JSON）。"""

from __future__ import annotations

import json
import urllib.request
from typing import Any, List

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord


def _dig(obj: Any, dotted_path: str) -> Any:
    if not dotted_path:
        return obj
    cur = obj
    for key in dotted_path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(key)
        else:
            return None
    return cur


def fetch_json_feed(source_cfg: dict) -> List[JobRecord]:
    url = source_cfg.get("url", "").strip()
    source_name = source_cfg.get("name", "JSON源")
    items_path = source_cfg.get("items_path", "")
    field_map = source_cfg.get("field_map") or {}
    default_batch = source_cfg.get("default_batch", "2027春招")
    limit = int(source_cfg.get("limit", 50))

    if not url:
        return []

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Baofulc2027-JobCrawler/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    raw_items = _dig(payload, items_path) if items_path else payload
    if not isinstance(raw_items, list):
        return []

    jobs: List[JobRecord] = []
    for item in raw_items[:limit]:
        if not isinstance(item, dict):
            continue
        get_val = lambda target, default="": item.get(field_map.get(target, target), default)
        company = str(get_val("company_name", "")).strip()
        title = str(get_val("title", "")).strip()
        source_url = str(get_val("source_url", "") or get_val("apply_url", "")).strip()
        if not company or not title or not source_url:
            continue

        locations = get_val("locations", [])
        if isinstance(locations, str):
            locations = [x.strip() for x in locations.replace("、", ",").split(",") if x.strip()]

        directions = get_val("directions", [])
        if isinstance(directions, str):
            directions = [x.strip() for x in directions.replace("、", ",").split(",") if x.strip()]

        jobs.append(
            JobRecord(
                company_name=company,
                employer_type=str(get_val("employer_type", "other") or "other"),
                title=title,
                batch=str(get_val("batch", default_batch) or default_batch),
                directions=directions if isinstance(directions, list) else [],
                locations=locations if isinstance(locations, list) else [],
                apply_method=str(get_val("apply_method", "online") or "online"),
                apply_url=str(get_val("apply_url", source_url) or source_url),
                apply_email=str(get_val("apply_email", "") or ""),
                source_url=source_url,
                apply_start_at=get_val("apply_start_at", None),
                deadline_at=get_val("deadline_at", None),
                deadline_type=str(get_val("deadline_type", "exact" if get_val("deadline_at", None) else "rolling")),
                summary=str(get_val("summary", "") or ""),
                source_name=source_name,
                raw_text=json.dumps(item, ensure_ascii=False),
            )
        )
    return jobs
