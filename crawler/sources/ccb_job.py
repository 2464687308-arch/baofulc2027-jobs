"""中国建设银行 & 建信金融科技（建信金科）官方招聘直连适配器。

直连 https://job1.ccb.com 官方公开 JSON 接口（TXCODE=NHR104），
覆盖建信金融科技有限责任公司及中国建设银行总/分行 2027 届校园招聘（XY）、
实习生招聘（SX）与专项招聘（DX）中的计算机/金融科技岗位。
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from typing import List, Optional

from crawler.config import HTTP_TIMEOUT_SECONDS
from crawler.models import JobRecord
from crawler.status_engine import infer_batch, parse_beijing_dt

CCB_API_URL = "https://job1.ccb.com/tran/WCCMainPlatV5"
CCB_DETAIL_URL = "https://job1.ccb.com/cn/job/job_detail.html"
CCB_FINTECH_ORG_ID = "8ba3bc9962e2c55501636c1220b10648"

_TECH_KEYWORDS = (
    "科技", "金融科技", "软件", "开发", "研发", "数据", "算法", "信息",
    "计算机", "安全", "网安", "网络", "人工智能", "大数据", "运维",
    "架构", "测试", "数字化", "系统", "云计算", "技术",
)

_NON_TECH_EXCLUDE = (
    "柜员", "客服", "客户经理", "营销", "大堂", "会计", "财务", "法务",
    "审计", "人力", "行政", "党群", "综合柜员", "网点",
)

_MUNICIPALITIES = ("北京", "上海", "天津", "重庆")


def _normalize_ccb_cities(work_place: str) -> List[str]:
    """将 '上海市浦东新区' / '广东省深圳市、广州市' 规整为简洁城市名列表。"""
    text = (work_place or "").strip()
    if not text or text in ("不限", "全国", "-"):
        return []
    cities: List[str] = []
    for raw_part in re.split(r"[,，、;；/\s]+", text):
        part = raw_part.strip()
        if not part:
            continue
        city = ""
        for m in _MUNICIPALITIES:
            if part.startswith(m):
                city = m
                break
        if not city:
            match = re.search(r"([\u4e00-\u9fa5]{2,4})市", part)
            if match:
                cand = match.group(1)
                cand = re.sub(r"^.*(?:省|自治区)", "", cand)
                city = cand or match.group(1)
            else:
                cleaned = re.sub(r"^[\u4e00-\u9fa5]{2,5}(?:省|自治区)", "", part)
                cleaned = re.sub(r"(?:市|区|县|州|盟).*$", "", cleaned)
                city = cleaned or part[:3]
        if city and city not in cities:
            cities.append(city)
    return cities


def _is_tech_item(org_name: str, second_org: str, post_name: str) -> bool:
    org_blob = f"{org_name} {second_org}"
    if any(k in org_blob for k in ("建信金融科技", "大数据", "数据中心", "研发中心")):
        return True
    if any(k in post_name for k in _NON_TECH_EXCLUDE) and not any(k in post_name for k in _TECH_KEYWORDS):
        return False
    return any(k in post_name for k in _TECH_KEYWORDS)


def _infer_ccb_batch(plan_type: str, post_date: str, end_date: str, title: str, default_batch: str) -> str:
    if plan_type == "SX":
        return "2027实习"
    date_ref = end_date or post_date or ""
    if re.search(r"2027-0[1-6]", date_ref):
        return "2027春招"
    return infer_batch(
        title=title,
        published_at=post_date or None,
        deadline_at=end_date or None,
        fallback_batch=default_batch,
    )


def parse_ccb_item(item: dict, source_cfg: dict) -> Optional[JobRecord]:
    org_name = (item.get("orgName") or "").strip()
    second_org = (item.get("secondOName") or "").strip()
    post_name = (item.get("planPostName") or "").strip()
    if not post_name:
        return None

    only_tech = bool(source_cfg.get("only_tech", True))
    if only_tech and not _is_tech_item(org_name, second_org, post_name):
        return None

    is_fintech = ("建信金融科技" in org_name) or ("建信金融科技" in second_org)
    company_name = "建信金融科技" if is_fintech else "中国建设银行"
    if is_fintech:
        title = post_name
    else:
        org_label = second_org if (second_org and second_org != org_name) else org_name
        title = f"{org_label}-{post_name}" if org_label else post_name

    plan_id = (item.get("planId") or "").strip()
    plan_post = (item.get("planPost") or "").strip()
    plan_type = (item.get("planType") or "XY").strip().upper()
    org_id = (item.get("orgId") or "").strip()
    second_org_id = (item.get("secondOrgId") or org_id).strip()

    detail_query = urllib.parse.urlencode(
        {
            "planId": plan_id,
            "planPost": plan_post,
            "planType": plan_type,
            "orgId": org_id,
            "secondOrgId": second_org_id,
        }
    )
    apply_url = f"{CCB_DETAIL_URL}?{detail_query}"

    post_date = (item.get("postDate") or "").strip()
    end_date = (item.get("endDate") or "").strip()
    deadline_at: Optional[str] = None
    deadline_type = "rolling"
    if end_date:
        parsed_end = parse_beijing_dt(end_date)
        if parsed_end:
            deadline_at = parsed_end.isoformat()
            deadline_type = "exact"

    locations = _normalize_ccb_cities(item.get("workPlace") or "")
    batch = _infer_ccb_batch(
        plan_type=plan_type,
        post_date=post_date,
        end_date=end_date,
        title=title,
        default_batch=source_cfg.get("default_batch", "2027春招"),
    )

    plan_status = str(item.get("planStatus") or "").strip()
    is_closed = plan_status == "2"
    tags = ["央企", "国有六大行", "金融科技"]
    if is_fintech:
        tags.append("建信金科")

    source_name = source_cfg.get("name") or f"{company_name}官方招聘直连"
    summary = f"{org_name or company_name}官方直招 · {post_name}"
    if locations:
        summary += f" · 地点：{'/'.join(locations[:3])}"
    if end_date:
        summary += f" · 截止 {end_date}"

    return JobRecord(
        company_name=company_name,
        title=title,
        employer_type="central_soe",
        employer_tags=tags,
        batch=batch,
        directions=["通用科技", "后端", "数据"],
        is_cs_eligible=True,
        cs_eligible_note="计算机/软件工程/数据/电子信息等理工科专业可投（需 CET-4 ≥ 425）",
        education="bachelor",
        locations=locations,
        apply_status="closed" if is_closed else "open",
        apply_method="online",
        apply_url=apply_url,
        source_url=apply_url,
        source_name=source_name,
        deadline_at=deadline_at,
        deadline_type=deadline_type,
        closed_reason="建行官网已标记报名结束" if is_closed else "",
        summary=summary,
        raw_text=f"{company_name} {org_name} {post_name} {item.get('workPlace', '')} 截止:{end_date}",
    )


def _call_ccb_nhr104(params: dict) -> dict:
    query = {
        "CCB_IBSVersion": "V5",
        "isAjaxRequest": "true",
        "SERVLET_NAME": "WCCMainPlatV5",
        "TXCODE": "NHR104",
        **params,
    }
    url = f"{CCB_API_URL}?{urllib.parse.urlencode(query)}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://job1.ccb.com/cn/job/plan_index.html?planType=XY",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        raw = resp.read().decode("utf-8", errors="replace").strip()
    return json.loads(raw)


def fetch_ccb_jobs(source_cfg: dict) -> List[JobRecord]:
    plan_types = list(source_cfg.get("plan_types") or ["XY", "SX", "DX"])
    org_id = (source_cfg.get("org_id") or "").strip()
    only_effective = bool(source_cfg.get("only_effective", True))
    max_pages = int(source_cfg.get("max_pages", 5))
    page_size = int(source_cfg.get("page_size", 20))
    limit = int(source_cfg.get("limit", 40))

    seen = set()
    jobs: List[JobRecord] = []

    for plan_type in plan_types:
        if len(jobs) >= limit:
            break
        for page in range(1, max_pages + 1):
            if len(jobs) >= limit:
                break
            params = {
                "planType": plan_type,
                "viewFffectivePost": "1" if only_effective else "0",
                "PAGE_JUMP": page,
                "REC_IN_PAGE": page_size,
            }
            if org_id:
                params["orgId"] = org_id
            data = _call_ccb_nhr104(params)
            if str(data.get("SUCCESS", "")).lower() == "false":
                break
            items = data.get("planPostList") or []
            if not items:
                break
            for item in items:
                uniq = (
                    item.get("planId"),
                    item.get("planPost"),
                    item.get("orgId"),
                    item.get("secondOrgId"),
                )
                if uniq in seen:
                    continue
                seen.add(uniq)
                rec = parse_ccb_item(item, source_cfg)
                if rec:
                    jobs.append(rec)
                    if len(jobs) >= limit:
                        break
            total_page = int(data.get("TOTAL_PAGE") or 1)
            if page >= total_page:
                break

    return jobs
