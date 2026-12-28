"""北森（*.zhiye.com）企业官方校招接口适配器。

直接对接央企/国企/科技公司北森校招官网的公开 JSON 列表接口，
获取精确到具体岗位名称、工作城市、专业要求、截止时间与直投链接的校招岗位。
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import List, Set

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord
from crawler.status_engine import infer_batch, infer_education, parse_beijing_dt

_EXPERIENCED_HIRE_RE = re.compile(r"[3-9]\s*年及以上[^\n。；;]{0,12}(?:工作|开发|研发|从业|相关|项目)经验")

_CS_TITLE_INCLUDE = (
    "软件", "开发", "研发", "算法", "计算机", "数据", "人工智能", "ai",
    "前端", "后端", "全栈", "测试", "测开", "安全", "网安", "信息", "云计算",
    "架构", "嵌入式", "soc", "芯片", "机器人", "ros", "运维", "网络", "系统",
    "科技", "数字化", "大数据", "数据库", "java", "c++", "python", "go",
)

_NON_CS_TITLE_EXCLUDE = (
    "销售", "财务", "会计", "出纳", "人力", "党群", "党建", "文秘", "行政",
    "法务", "审计", "采购", "土建", "暖通", "给排水", "临床", "医学", "市场",
    "客服", "翻译", "厨师", "保安", "司机", "投资发展",
    "工艺", "机械设计", "武器系统", "微波武器", "化工", "冶金", "精馏", "爆破",
)

_PLACEHOLDER_DATES = ("0001-01-01", "2222-02-02", "2099-", "9999-")


def _normalize_city(raw_loc: str) -> str:
    """将 '湖北省·武汉市' / '四川省·成都市·高新区' / '上海市·浦东新区' 规范化为简洁城市名。"""
    text = (raw_loc or "").strip()
    if not text or text in ("不限", "无", "-"):
        return ""
    parts = [p.strip() for p in re.split(r"[·/\-—\s]+", text) if p.strip()]
    if not parts:
        return ""
    # 优先取包含“市”或直辖市的段
    for p in parts:
        if p in ("北京市", "上海市", "天津市", "重庆市", "北京", "上海", "天津", "重庆"):
            return p.rstrip("市")
    for p in parts:
        if p.endswith("市") and len(p) >= 2:
            return p[:-1]
    if len(parts) >= 2 and parts[0].endswith(("省", "自治区")):
        return parts[1].rstrip("市州盟")
    return parts[0].rstrip("省市")


def _clean_multiline(text: str, max_len: int = 120) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    return cleaned[:max_len]


def _is_valid_deadline(date_str: str) -> bool:
    if not date_str:
        return False
    return not any(date_str.startswith(p) for p in _PLACEHOLDER_DATES)


def fetch_beisen_jobs(source_cfg: dict) -> List[JobRecord]:
    host = source_cfg.get("host", "").rstrip("/")
    if not host:
        return []

    company_name = source_cfg.get("company_name") or host
    employer_type = source_cfg.get("employer_type", "central_soe")
    default_batch = source_cfg.get("default_batch", "2027校招")
    base_keywords = list(source_cfg.get("keywords") or ["软件", "算法", "计算机"])
    # 优先检索春招提前批 / 春招 / 提前批，确保抢跑批次始终优先入库不被 limit 挤掉
    keywords = list(dict.fromkeys(["春招提前批", "春招", "提前批", *base_keywords]))
    category = list(source_cfg.get("category") or ["2"])
    page_size = int(source_cfg.get("page_size", 15))
    limit = int(source_cfg.get("limit", 15))
    source_name = source_cfg.get("name") or f"{company_name}校招官网"
    apply_path = source_cfg.get("apply_path", "/campus/jobs")

    seen_ids: Set[str] = set()
    jobs: List[JobRecord] = []

    for kw in keywords:
        if len(jobs) >= limit:
            break
        payload = json.dumps(
            {
                "PageIndex": 0,
                "PageSize": page_size,
                "KeyWords": kw,
                "Category": category,
                "DisplayFields": [
                    "LocId",
                    "LocNames",
                    "Org",
                    "PostDate",
                    "EndTime",
                    "Degree",
                    "Require",
                    "Duty",
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")

        req = urllib.request.Request(
            f"{host}/api/Jobad/GetJobAdPageList",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            res = json.loads(resp.read().decode("utf-8", errors="replace"))

        for item in res.get("Data") or []:
            job_uuid = str(item.get("Id") or "").strip()
            title = str(item.get("JobAdName") or "").strip()
            if not job_uuid or not title or job_uuid in seen_ids:
                continue

            title_low = title.lower()
            if any(ex in title_low for ex in _NON_CS_TITLE_EXCLUDE):
                continue
            if not any(inc in title_low for inc in _CS_TITLE_INCLUDE):
                continue

            seen_ids.add(job_uuid)

            raw_locs = item.get("LocNames") or []
            cities: List[str] = []
            for loc in raw_locs:
                c = _normalize_city(str(loc))
                if c and c not in cities:
                    cities.append(c)

            org_name = str(item.get("Org") or "").strip()
            req_text = _clean_multiline(str(item.get("Require") or ""), 200)
            duty_text = _clean_multiline(str(item.get("Duty") or ""), 120)

            # 过滤混入北森校招分类的社招岗位（如要求 3 年及以上工作/开发经验且未提应届/校招）
            if _EXPERIENCED_HIRE_RE.search(req_text) and not any(k in (title + req_text) for k in ("应届", "校招", "2027", "27届")):
                continue

            end_raw = str(item.get("EndTime") or "")
            deadline_at = None
            deadline_type = "rolling"
            if _is_valid_deadline(end_raw):
                dt = parse_beijing_dt(end_raw)
                if dt:
                    deadline_at = dt.isoformat(timespec="seconds")
                    deadline_type = "exact"

            post_raw = str(item.get("PostDate") or "")
            published_at = ""
            if _is_valid_deadline(post_raw):
                pdt = parse_beijing_dt(post_raw)
                if pdt:
                    published_at = pdt.isoformat(timespec="seconds")

            apply_url = f"{host}{apply_path}?id={job_uuid}"
            batch = infer_batch(
                title=title,
                raw_text=req_text,
                published_at=published_at,
                deadline_at=deadline_at,
                fallback_batch=default_batch,
            )

            summary_parts = []
            if org_name:
                summary_parts.append(f"用人单位：{org_name}")
            if duty_text:
                summary_parts.append(duty_text)
            summary = "；".join(summary_parts)[:140]

            cs_note = req_text[:100] if req_text else "计算机/软件/电子信息等相关专业可投（详见官网要求）"
            degree_raw = str(item.get("Degree") or "").strip()
            education = infer_education(title=title, raw_text=req_text, degree_hint=degree_raw)

            jobs.append(
                JobRecord(
                    company_name=company_name,
                    employer_type=employer_type,
                    title=title,
                    batch=batch,
                    locations=cities[:6],
                    is_cs_eligible=True,
                    cs_eligible_note=cs_note,
                    education=education,
                    apply_method="online",
                    apply_url=apply_url,
                    source_url=apply_url,
                    deadline_at=deadline_at,
                    deadline_type=deadline_type,
                    summary=summary,
                    source_name=source_name,
                    published_at=published_at,
                    raw_text=f"{company_name} {org_name} {title}\n地点：{','.join(cities)}\n要求：{req_text}\n职责：{duty_text}",
                )
            )
            if len(jobs) >= limit:
                break

    return jobs
