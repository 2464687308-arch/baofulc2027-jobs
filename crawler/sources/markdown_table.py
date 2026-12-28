"""GitHub / 开源 Markdown 校招汇总表格适配器。

支持解析标准 Markdown 表格（含加粗 **公司**、同公司续行符号 ↳、发布日/截止日/行业/状态列），
并支持按行业/岗位关键词过滤，只保留计算机专业可投递的优质岗位。
"""

from __future__ import annotations

import re
import urllib.request
from typing import Dict, List, Optional, Tuple

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord
from crawler.status_engine import infer_batch, parse_beijing_dt

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_HTML_LINK_RE = re.compile(r'<a\s+[^>]*href=["\'](https?://[^"\']+)["\'][^>]*>([\s\S]*?)</a>', re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_BARE_URL_RE = re.compile(r"https?://[^\s|<>()\"']+")
_PLACEHOLDERS = {"", "-", "—", "–", "--", "n/a", "none", "待定", "无", "不限"}
_CONT_MARKERS = {"↳", "〃", "同上", "↑"}

_HEADER_ALIASES: Dict[str, Tuple[str, ...]] = {
    "company": ("公司", "企业", "单位", "company", "organization", "名称"),
    "employer_type": ("性质", "类型", "类别", "type"),
    "industry": ("行业", "领域", "industry", "sector"),
    "title": ("岗位", "职位", "校招项目", "方向", "项目", "role", "position", "title"),
    "locations": ("地点", "城市", "市场", "base", "location", "city"),
    "published_at": ("发布", "更新日期", "更新时间", "posted", "date"),
    "deadline": ("截止", "deadline", "结束时间", "截至"),
    "status": ("状态", "status", "开放"),
    "apply_url": ("官方直投", "投递", "网申", "链接", "入口", "link", "apply", "application", "url", "官网"),
    "batch": ("批次", "届别", "batch"),
    "summary": ("备注", "说明", "要求", "note", "notes", "专业", "在招数"),
}


def _strip_md_formatting(text: str) -> str:
    cleaned = _HTML_TAG_RE.sub(" ", text or "")
    cleaned = re.sub(r"[*_`~]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_text_and_url(cell: str) -> Tuple[str, str]:
    cell = (cell or "").strip()
    m = _MD_LINK_RE.search(cell)
    if m:
        label = _strip_md_formatting(m.group(1))
        url = m.group(2).strip()
        clean = _strip_md_formatting(_MD_LINK_RE.sub(label, cell))
        return clean, url
    hm = _HTML_LINK_RE.search(cell)
    if hm:
        url = hm.group(1).strip()
        label = _strip_md_formatting(hm.group(2))
        clean = _strip_md_formatting(_HTML_LINK_RE.sub(label, cell))
        return clean or label, url
    u = _BARE_URL_RE.search(cell)
    if u:
        return _strip_md_formatting(cell), u.group(0).strip()
    return _strip_md_formatting(cell), ""


def _map_headers(headers: List[str]) -> Dict[str, int]:
    col_map: Dict[str, int] = {}
    for idx, raw_h in enumerate(headers):
        h = _strip_md_formatting(raw_h).lower()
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
    default_employer_type: str = "other",
    default_directions: Optional[List[str]] = None,
    include_keywords: Optional[List[str]] = None,
    exclude_keywords: Optional[List[str]] = None,
    limit: int = 100,
) -> List[JobRecord]:
    lines = markdown_text.splitlines()
    jobs: List[JobRecord] = []
    inc_kws = [k.lower() for k in (include_keywords or [])]
    exc_kws = [k.lower() for k in (exclude_keywords or [])]

    current_section = ""
    i = 0
    while i < len(lines) - 2 and len(jobs) < limit:
        raw_line = lines[i].strip()
        if raw_line.startswith("#"):
            current_section = _strip_md_formatting(raw_line.lstrip("#").strip())
            i += 1
            continue

        sep = lines[i + 1].strip()
        if "|" in raw_line and "|" in sep and re.match(r"^\|?[\s:\-|]+\|?$", sep):
            headers = [c.strip() for c in raw_line.strip("|").split("|")]
            col_map = _map_headers(headers)
            if "company" in col_map and ("apply_url" in col_map or "title" in col_map):
                i += 2
                last_company = ""
                while i < len(lines) and "|" in lines[i] and len(jobs) < limit:
                    row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    i += 1
                    if len(row_cells) < 2:
                        continue
                    record, last_company = _row_to_job(
                        row_cells,
                        col_map,
                        last_company=last_company,
                        section_hint=current_section,
                        source_name=source_name,
                        fallback_url=source_url,
                        default_batch=default_batch,
                        default_employer_type=default_employer_type,
                        default_directions=default_directions or [],
                    )
                    if not record:
                        continue
                    haystack = f"{record.company_name} {record.title} {record.summary} {record.raw_text}".lower()
                    if exc_kws and any(k in haystack for k in exc_kws):
                        continue
                    if inc_kws and not any(k in haystack for k in inc_kws):
                        continue
                    jobs.append(record)
                continue
        i += 1
    return jobs


def _row_to_job(
    cells: List[str],
    col_map: Dict[str, int],
    last_company: str,
    section_hint: str,
    source_name: str,
    fallback_url: str,
    default_batch: str,
    default_employer_type: str,
    default_directions: List[str],
) -> Tuple[Optional[JobRecord], str]:
    get_cell = lambda k: cells[col_map[k]] if k in col_map and col_map[k] < len(cells) else ""

    comp_text, comp_url = _extract_text_and_url(get_cell("company"))
    if comp_text in _CONT_MARKERS:
        comp_text = last_company
    elif comp_text:
        last_company = comp_text

    title_text, title_url = _extract_text_and_url(get_cell("title"))
    link_text, apply_url = _extract_text_and_url(get_cell("apply_url"))

    final_url = apply_url or title_url or comp_url or fallback_url
    if not comp_text or comp_text.lower() in _PLACEHOLDERS or not final_url:
        return None, last_company

    title = title_text or f"{default_batch}技术/计算机校招"
    loc_text, _ = _extract_text_and_url(get_cell("locations"))
    if loc_text.lower() in _PLACEHOLDERS:
        locations: List[str] = []
    else:
        locations = [x.strip() for x in re.split(r"[,，/、\s]+", loc_text) if x.strip() and x.strip().lower() not in _PLACEHOLDERS][:8]

    deadline_raw, _ = _extract_text_and_url(get_cell("deadline"))
    deadline_at = None
    deadline_type = "rolling"
    if deadline_raw.lower() not in _PLACEHOLDERS:
        m_date = re.search(r"(20\d{2}[年/\-]\d{1,2}[月/\-]\d{1,2}日?(?:\s*\d{1,2}:\d{2})?)", deadline_raw)
        if m_date:
            dt = parse_beijing_dt(m_date.group(1))
            deadline_at = dt.isoformat(timespec="seconds") if dt else m_date.group(1)
            deadline_type = "exact"

    pub_raw, _ = _extract_text_and_url(get_cell("published_at"))
    published_at = ""
    if pub_raw.lower() not in _PLACEHOLDERS:
        pdt = parse_beijing_dt(pub_raw)
        if pdt:
            published_at = pdt.isoformat(timespec="seconds")

    status_raw, _ = _extract_text_and_url(get_cell("status"))
    closed_reason = ""
    apply_status = "open"
    if any(k in status_raw for k in ("已截止", "已关闭", "已结束", "停止")):
        apply_status = "closed"
        closed_reason = f"来源标注「{status_raw}」"

    emp_hint_text, _ = _extract_text_and_url(get_cell("employer_type"))
    industry_text, _ = _extract_text_and_url(get_cell("industry"))
    batch_text, _ = _extract_text_and_url(get_cell("batch"))
    note_text, _ = _extract_text_and_url(get_cell("summary"))

    batch = batch_text or infer_batch(
        title=title,
        raw_text=f"{section_hint} {note_text}",
        published_at=published_at,
        deadline_at=deadline_at,
        fallback_batch=default_batch,
    )

    summary_parts = []
    if industry_text and industry_text.lower() not in _PLACEHOLDERS:
        summary_parts.append(f"行业：{industry_text}")
    if section_hint and len(section_hint) <= 24:
        summary_parts.append(f"分类：{section_hint}")
    if note_text and note_text.lower() not in _PLACEHOLDERS:
        summary_parts.append(note_text)
    summary = "；".join(summary_parts)[:140]

    raw_text = (
        f"单位：{comp_text} {emp_hint_text}\n"
        f"行业：{industry_text}\n"
        f"分类：{section_hint}\n"
        f"岗位：{title}\n"
        f"地点：{loc_text}\n"
        f"状态：{status_raw}\n"
        f"截止：{deadline_raw}\n"
        f"备注：{note_text} {link_text}"
    )

    return (
        JobRecord(
            company_name=comp_text,
            employer_type=default_employer_type,
            title=title,
            batch=batch,
            directions=list(default_directions),
            locations=locations,
            apply_status=apply_status,
            apply_method="online",
            apply_url=final_url,
            source_url=fallback_url or final_url,
            deadline_at=deadline_at,
            deadline_type=deadline_type,
            summary=summary,
            source_name=source_name,
            closed_reason=closed_reason,
            published_at=published_at,
            raw_text=raw_text,
        ),
        last_company,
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
        default_employer_type=source_cfg.get("default_employer_type", "other"),
        default_directions=list(source_cfg.get("default_directions") or []),
        include_keywords=list(source_cfg.get("include_keywords") or []),
        exclude_keywords=list(source_cfg.get("exclude_keywords") or []),
        limit=int(source_cfg.get("limit", 100)),
    )
