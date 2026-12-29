"""通用公开 HTML 公告列表抓取器（适合高校就业网、央国企/事业单位招聘公告栏）。

纯标准库 html.parser 实现：按正则/关键词提取公告链接与标题，
并可选跟进抓取详情页正文交给 AIEnricher 自动提取单位性质、截止时间、邮箱与 CS 专业要求。
"""

from __future__ import annotations

import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import List, Tuple

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord
from crawler.status_engine import infer_batch, infer_education

_KNOWN_CITIES = (
    "北京", "上海", "天津", "重庆", "深圳", "广州", "杭州", "南京", "成都", "武汉",
    "西安", "合肥", "苏州", "宁波", "青岛", "厦门", "长沙", "郑州", "福州", "哈尔滨",
    "沈阳", "大连", "济南", "昆明", "兰州", "太原", "海口", "贵阳", "南宁", "长春",
    "南昌", "石家庄", "珠海", "无锡", "常州", "佛山", "东莞", "温州", "烟台", "徐州",
    "呼和浩特", "乌鲁木齐", "银川", "西宁", "拉萨", "清远", "莆田", "岳麓山",
)


def _infer_city_from_title(title: str, default_locations: List[str]) -> List[str]:
    found: List[str] = []
    for city in _KNOWN_CITIES:
        if city in title:
            norm = "长沙" if city == "岳麓山" else city
            if norm not in found:
                found.append(norm)
    return found or list(default_locations)


class _LinkExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[Tuple[str, str]] = []
        self._href: str = ""
        self._buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag.lower() == "a":
            attr_map = dict(attrs)
            self._href = (attr_map.get("href") or "").strip()
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._href:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href:
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if text:
                self.links.append((text, self._href))
            self._href = ""
            self._buf = []


def _html_to_text(html: str) -> str:
    cleaned = re.sub(r"<(script|style)[^>]*>[\s\S]*?</\1>", " ", html, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _fetch_html(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        },
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")


def fetch_html_list(source_cfg: dict) -> List[JobRecord]:
    list_url = source_cfg.get("url", "").strip()
    if not list_url:
        return []
    source_name = source_cfg.get("name", "高校/单位公告栏")
    default_company = source_cfg.get("default_company_name", "").strip()
    default_locations = list(source_cfg.get("default_locations") or [])
    default_batch = source_cfg.get("default_batch", "2027春招")
    default_employer_type = source_cfg.get("default_employer_type", "other")
    title_keywords = [
        k.lower()
        for k in (source_cfg.get("title_keywords") or ["招聘", "校招", "春招提前批", "提前批", "春招", "实习", "招录"])
    ]
    exclude_keywords = [
        k.lower()
        for k in (source_cfg.get("exclude_keywords") or ["结果公示", "拟聘", "公示", "暂行规定", "幼儿园", "中小学"])
    ]
    url_pattern = source_cfg.get("url_pattern", "")
    default_directions = list(source_cfg.get("default_directions") or [])
    default_tags = list(source_cfg.get("default_tags") or [])
    assume_cs = bool(source_cfg.get("assume_cs_eligible", False))
    fetch_detail = bool(source_cfg.get("fetch_detail", False))
    limit = int(source_cfg.get("limit", 20))

    html = _fetch_html(list_url)
    parser = _LinkExtractor()
    parser.feed(html)

    seen_urls = set()
    jobs: List[JobRecord] = []
    for title, href in parser.links:
        title = title.replace("\xa0", " ").strip()
        title = re.sub(r"^\d+\.\s*", "", title).strip()
        # 清理资讯站点拼接在标题后的导语片段（如 " 刚刚，..." / " 今天，..."）
        title = re.split(r"\s+(?:刚刚|今天|日前|近日|最新)[，,]", title)[0].strip()
        if len(title) < 8:
            continue
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        full_url = urllib.parse.urljoin(list_url, href)
        if full_url in seen_urls:
            continue
        t_low = title.lower()
        if exclude_keywords and any(ex in t_low for ex in exclude_keywords):
            continue
        if title_keywords and not any(k in t_low for k in title_keywords):
            continue
        if url_pattern and not re.search(url_pattern, full_url):
            continue
        seen_urls.add(full_url)

        raw_text = title
        if fetch_detail:
            try:
                raw_text = f"{title}\n{_html_to_text(_fetch_html(full_url))[:4000]}"
            except Exception:
                pass

        clean_head = re.sub(r"^[^！!]{1,14}[！!]\s*", "", title)
        clean_head = re.sub(r"^202\d(?:年度|年)?\s*", "", clean_head)
        company = default_company or re.split(
            r"202\d|公开招聘|校园招聘|招聘公告|招聘启事|招聘简章|考试公告|统考公告|人才招聘|人才引进|诚聘|春招|秋招|（",
            clean_head,
        )[0].strip("【】[]()（）-—:：丨| ")
        locations = _infer_city_from_title(title, default_locations)
        batch = infer_batch(title=title, raw_text=raw_text, fallback_batch=default_batch)
        education = infer_education(title=title, raw_text=raw_text)

        tags = list(default_tags)
        if default_employer_type == "public_institution" and not any(k in title for k in ("编外", "非事业编", "派遣")):
            if "事业编" not in tags:
                tags.insert(0, "事业编")

        jobs.append(
            JobRecord(
                company_name=company[:28] or source_name,
                employer_type=default_employer_type,
                employer_tags=tags,
                title=title[:100],
                batch=batch,
                directions=list(default_directions),
                is_cs_eligible=True if assume_cs else True,
                cs_eligible_note="计算机/软件/网安/人工智能/电子信息等相关专业可投（具体以公告岗位表为准）",
                education=education,
                locations=locations,
                apply_method="notice_only",
                apply_url=full_url,
                source_url=full_url,
                deadline_type="rolling",
                summary=f"{source_name}收录；{title[:80]}",
                source_name=source_name,
                raw_text=raw_text + (" 计算机 软件 信息" if assume_cs else ""),
            )
        )
        if len(jobs) >= limit:
            break
    return jobs
