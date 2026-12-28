"""GitHub / 开源 Markdown 校招汇总表格适配器。

可解析标准 Markdown 表格（如开源 2027 届计算机校招/实习汇总 README.md），
自动识别公司名、单位性质、岗位/批次、投递链接、城市与截止时间列。
"""

from __future__ import annotations

import re
import urllib.request
from typing import Dict, List, Optional, Tuple

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BARE_URL_RE = re.compile(r"https?://[^\s|<>()]+")

_HEADER_ALIASES: Dict[str, Tuple[str, ...]] = {
    "company": ("公司", "企业", "单位", "company", "organization", "名称"),
    "employer_type": ("性质", "类型", "类别", "type", "国企", "央企"),
    "title": ("岗位", "职位", "方向", "项目", "role", "position", "title"),
    "locations": ("地点", "城市", "base", "location", "city"),
    "deadline": ("截止", "deadline", "结束时间", "时间", "投递时间"),
    "apply_url": ("投递", "网申", "链接", "入口", "link", "apply", "url", "官网"),
    "batch": ("批次", "届别", "batch"),
    "summary": ("备注", "说明", "要求", "note", "notes", "专业"),
}


def _extract_text_and_url(cell: str) -> Tuple[str, str]:
    cell = (cell or "").strip()
    m = _MD_LINK_RE.search(cell)
    if m:
        label = m.group(1).strip()
        url = m.group(2).strip()
        clean = _MD_LINK_RE.sub(label, cell).strip()
        return clean, url
    u = _BARE_URL_RE.search(cell)
    if u:
        return cell, u.group(0).strip()
    return cell, ""


def _map_headers(headers: List[str]) -> Dict[str, int]:
    col_map: Dict[str, int] = {}
    for idx, raw_h in enumerate(headers):
        h = raw_h.strip().lower()
        for field, aliases in _HEADER_ALIASES.items():
            if field in col_map:
                continue
            if any(a.lower() in h for a in aliases):
                col_map[field] = idx
    return col_map


def parse_markdown_tables(
    markdown_text: str,
    source_name: str = "Markdown校招表",
    source_url: str = "",
    default_batch: str = "2027春招",
    limit: int = 100,
) -> List[JobRecord]:
    lines = markdown_text.splitlines()
    jobs: List[JobRecord] = []
    i = 0
    while i < len(lines) - 2 and len(jobs) < limit:
        line = lines[i].strip()
        sep = lines[i + 1].strip()
        if "|" in line and "|" in sep and re.match(r"^\|?[\s:\-|]+\|?$", sep):
            headers = [c.strip() for c in line.strip("|").split("|")]
            col_map = _map_headers(headers)
            if "company" in col_map and ("apply_url" in col_map or "title" in col_map):
                i += 2
                while i < len(lines) and "|" in lines[i] and len(jobs) < limit:
                    row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    i += 1
                    if len(row_cells) < 2:
                        continue
                    record = _row_to_job(row_cells, col_map, source_name, source_url, default_batch)
                    if record:
                        jobs.append(record)
                continue
        i += 1
    return jobs


def _row_to_job(
    cells: List[str],
    col_map: Dict[str, int],
    source_name: str,
    fallback_url: str,
    default_batch: str,
) -> Optional[JobRecord]:
    get_cell = lambda k: cells[col_map[k]] if k in col_map and col_map[k] < len(cells) else ""

    comp_text, comp_url = _extract_text_and_url(get_cell("company"))
    title_text, title_url = _extract_text_and_url(get_cell("title"))
    link_text, apply_url = _extract_text_and_url(get_cell("apply_url"))

    final_url = apply_url or title_url or comp_url or fallback_url
    if not comp_text or not final_url:
        return None

    title = title_text or f"{default_batch}技术/计算机校招"
    loc_text, _ = _extract_text_and_url(get_cell("locations"))
    locations = [x.strip() for x in re.split(r"[,，/、\s]+", loc_text) if x.strip()][:8]

    deadline_raw, _ = _extract_text_and_url(get_cell("deadline"))
    deadline_at = None
    deadline_type = "rolling"
    m_date = re.search(r"(20\d{2}[年/\-]\d{1,2}[月/\-]\d{1,2}日?(?:\s*\d{1,2}:\d{2})?)", deadline_raw)
    if m_date:
        deadline_at = m_date.group(1)
        deadline_type = "exact"

    emp_hint_text, _ = _extract_text_and_url(get_cell("employer_type"))
    batch_text, _ = _extract_text_and_url(get_cell("batch"))
    note_text, _ = _extract_text_and_url(get_cell("summary"))

    raw_text = f"单位：{comp_text} {emp_hint_text}\n岗位：{title}\n地点：{loc_text}\n截止：{deadline_raw}\n备注：{note_text} {link_text}"

    return JobRecord(
        company_name=comp_text,
        title=title,
        batch=batch_text or default_batch,
        locations=locations,
        apply_method="online",
        apply_url=final_url,
        source_url=fallback_url or final_url,
        deadline_at=deadline_at,
        deadline_type=deadline_type,
        summary=note_text[:140],
        source_name=source_name,
        raw_text=raw_text,
    )


def fetch_markdown_table(source_cfg: dict) -> List[JobRecord]:
    url = source_cfg.get("url", "").strip()
    if not url:
        return []
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Baofulc2027-JobCrawler/1.0"},
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    return parse_markdown_tables(
        text,
        source_name=source_cfg.get("name", "Markdown校招表"),
        source_url=source_cfg.get("source_page_url") or url,
        default_batch=source_cfg.get("default_batch", "2027春招"),
        limit=int(source_cfg.get("limit", 100)),
    )
