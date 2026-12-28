"""通用 RSS / Atom 订阅源适配器（适合高校就业网、RSSHub、招聘专栏等）。"""

from __future__ import annotations

import re
import urllib.request
import xml.etree.ElementTree as ET
from typing import List

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text or "").strip()


def fetch_rss_feed(source_cfg: dict) -> List[JobRecord]:
    url = source_cfg.get("url", "").strip()
    source_name = source_cfg.get("name", "RSS源")
    default_batch = source_cfg.get("default_batch", "2027春招")
    default_employer_type = source_cfg.get("default_employer_type", "other")
    limit = int(source_cfg.get("limit", 30))

    if not url:
        return []

    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Baofulc2027-JobCrawler/1.0 (+https://zhaopin.baofulc2027.top)"},
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    jobs: List[JobRecord] = []

    # RSS 2.0: <channel><item>
    items = root.findall(".//item")
    if items:
        for item in items[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = _strip_html(item.findtext("description") or "")
            if not title or not link:
                continue
            company = _guess_company_from_title(title)
            jobs.append(
                JobRecord(
                    company_name=company,
                    employer_type=default_employer_type,
                    title=title,
                    batch=default_batch,
                    apply_method="online",
                    apply_url=link,
                    source_url=link,
                    deadline_type="rolling",
                    summary=desc[:140],
                    source_name=source_name,
                    raw_text=f"{title}\n{desc}",
                )
            )
        return jobs

    # Atom: <entry>
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    entries = root.findall("atom:entry", ns) or root.findall(".//entry")
    for entry in entries[:limit]:
        title = (entry.findtext("atom:title", default="", namespaces=ns) or entry.findtext("title") or "").strip()
        link_el = entry.find("atom:link", ns)
        if link_el is None:
            link_el = entry.find("link")
        link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
        summary = _strip_html(
            entry.findtext("atom:summary", default="", namespaces=ns)
            or entry.findtext("atom:content", default="", namespaces=ns)
            or entry.findtext("summary")
            or ""
        )
        if not title or not link:
            continue
        jobs.append(
            JobRecord(
                company_name=_guess_company_from_title(title),
                employer_type=default_employer_type,
                title=title,
                batch=default_batch,
                apply_method="online",
                apply_url=link,
                source_url=link,
                deadline_type="rolling",
                summary=summary[:140],
                source_name=source_name,
                raw_text=f"{title}\n{summary}",
            )
        )
    return jobs


def _guess_company_from_title(title: str) -> str:
    cleaned = re.sub(r"^[\[【(（][^\]】)）]+[\]】)）]\s*", "", title).strip()
    parts = re.split(r"[\s\-—|:：]+|202\d届|校园招聘|春招|秋招|实习", cleaned)
    for part in parts:
        if len(part.strip()) >= 2:
            return part.strip()[:24]
    return cleaned[:24] or "未知单位"
