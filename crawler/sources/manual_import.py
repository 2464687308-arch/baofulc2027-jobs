"""本地人工精选 / 社区投稿 JSON 导入适配器。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from crawler.config import MANUAL_JOBS_PATH
from crawler.models import JobRecord


def fetch_manual_jobs(path: Path = MANUAL_JOBS_PATH) -> List[JobRecord]:
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("jobs", [])
    jobs: List[JobRecord] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        company = str(item.get("company_name", "")).strip()
        title = str(item.get("title", "")).strip()
        source_url = str(item.get("source_url") or item.get("apply_url") or "").strip()
        if not company or not title or not source_url:
            continue
        jobs.append(
            JobRecord(
                company_name=company,
                employer_type=str(item.get("employer_type", "other")),
                employer_tags=list(item.get("employer_tags") or []),
                title=title,
                batch=str(item.get("batch", "2027春招")),
                directions=list(item.get("directions") or []),
                is_cs_eligible=bool(item.get("is_cs_eligible", True)),
                cs_eligible_note=str(item.get("cs_eligible_note", "计算机及相关专业可投")),
                locations=list(item.get("locations") or []),
                apply_method=str(item.get("apply_method", "online")),
                apply_url=str(item.get("apply_url") or ""),
                apply_email=str(item.get("apply_email") or ""),
                email_subject_tpl=str(item.get("email_subject_tpl") or ""),
                source_url=source_url,
                apply_start_at=item.get("apply_start_at"),
                deadline_at=item.get("deadline_at"),
                deadline_type=str(item.get("deadline_type", "exact" if item.get("deadline_at") else "rolling")),
                summary=str(item.get("summary") or ""),
                source_name=str(item.get("source_name") or "站长精选"),
                raw_text=str(item.get("raw_text") or ""),
            )
        )
    return jobs
