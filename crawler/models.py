"""岗位数据结构与去重指纹生成。"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from crawler.status_engine import compute_apply_status, infer_education, now_beijing


def build_dedup_key(company_name: str, batch: str, title: str, apply_url: str = "") -> str:
    """基于公司名 + 批次 + 岗位标题（归一化）生成稳定去重键。"""
    norm = lambda s: re.sub(r"[\s\-_/（）()【】\[\]·,，.。]+", "", (s or "").strip().lower())
    base = f"{norm(company_name)}|{norm(batch)}|{norm(title)}"
    if not norm(title) and apply_url:
        base = f"{norm(company_name)}|{norm(batch)}|{apply_url.strip().lower()}"
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]
    return f"job_{digest}"


@dataclass
class JobRecord:
    company_name: str
    title: str
    source_url: str
    source_name: str
    employer_type: str = "other"  # central_soe | local_soe | public_institution | private | foreign | other
    employer_tags: List[str] = field(default_factory=list)
    batch: str = "2027春招"
    directions: List[str] = field(default_factory=list)
    is_cs_eligible: bool = True
    cs_eligible_note: str = "计算机/软件/网安/电子信息等相关专业可投"
    education: str = "unknown"  # bachelor | master | phd | unknown
    locations: List[str] = field(default_factory=list)
    apply_status: str = "open"  # open | closing_soon | upcoming | closed | unknown
    apply_method: str = "online"  # online | email | wechat | notice_only
    apply_url: str = ""
    apply_email: str = ""
    email_subject_tpl: str = ""
    apply_start_at: Optional[str] = None
    deadline_at: Optional[str] = None
    deadline_type: str = "exact"  # exact | rolling | batch
    summary: str = ""
    closed_reason: str = ""
    dedup_key: str = ""
    last_verified_at: str = ""
    published_at: str = ""
    raw_text: str = ""

    def finalize(self) -> "JobRecord":
        now_iso = now_beijing().isoformat(timespec="seconds")
        if not self.dedup_key:
            self.dedup_key = build_dedup_key(
                self.company_name, self.batch, self.title, self.apply_url or self.source_url
            )
        if not self.published_at:
            self.published_at = now_iso
        if not self.last_verified_at:
            self.last_verified_at = now_iso
        if not self.apply_url and self.apply_method == "online":
            self.apply_url = self.source_url
        if self.education not in ("bachelor", "master", "phd"):
            self.education = infer_education(
                title=self.title,
                raw_text=f"{self.cs_eligible_note} {self.summary} {self.raw_text}",
            )

        status, reason = compute_apply_status(
            apply_start_at=self.apply_start_at,
            deadline_at=self.deadline_at,
            deadline_type=self.deadline_type,
            current_status=self.apply_status,
            closed_reason=self.closed_reason,
        )
        self.apply_status = status
        if reason and not self.closed_reason:
            self.closed_reason = reason
        return self

    def to_public_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("raw_text", None)
        return data
