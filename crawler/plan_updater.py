"""2027 重点日程表（site/data/plan.json）每日自动检索与增量同步器。

职责：
1. 永久保留用户在 plan.json 中手工整理的所有条目（auto_discovered != True），绝不覆写或删除。
2. 每日直连央行所属单位招聘平台、广东/上海/江苏人社厅、广州黄埔官方公告栏，
   并结合 site/data/jobs.json 高匹配池，自动筛选符合条件（2027届计算机硕博/本硕、
   非仅限博士、非教师编、非聘用制、非实习、聚焦江浙沪/广深/成都/北京/武汉/重庆）
   的类似高价值机会（央国企/央行系/央企院所/重点事业编/15家银行春招），增量写入独立分组。
3. 为 24 条带 * 的往年预测项自动监测 2027 年新公告，一旦发布即挂上 live_2027_alert 提醒。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import ssl
import sys
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawler.ai_enricher import AIEnricher
from crawler.config import HTTP_TIMEOUT_SECONDS, SITE_DIR
from crawler.status_engine import is_phd_only, now_beijing, parse_beijing_dt

PLAN_JSON_PATH = SITE_DIR / "data" / "plan.json"
JOBS_JSON_PATH = SITE_DIR / "data" / "jobs.json"

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_TARGET_CITIES = (
    "上海", "杭州", "南京", "苏州", "宁波", "无锡", "昆山", "浙江", "江苏",
    "广州", "深圳", "珠海", "佛山", "东莞", "广东",
    "成都", "四川", "重庆", "北京", "武汉",
)

_TARGET_BANKS = (
    "招商银行", "上海银行", "杭州银行", "中信银行", "华夏银行", "平安银行",
    "杭州联合银行", "中国银行", "工商银行", "农业银行", "建设银行", "建信金融科技",
    "建信金科", "邮储银行", "邮政储蓄银行", "兴业银行", "浙商银行", "恒丰银行",
)

_PBC_FIN_INFRA_KWS = (
    "中国人民银行", "央行", "成方金信", "成方金融", "网联清算", "上海黄金交易所",
    "上海票据交易所", "中国印钞造币", "中国互联网金融协会", "中国银联",
    "跨境清算", "中央国债", "中国结算", "上海证券交易所", "深圳证券交易所",
    "北京证券交易所", "期货交易所", "清算总中心", "征信中心", "金融科技",
    "国家开发银行", "中国进出口银行", "中国农业发展银行",
)

_INSTITUTE_KWS = (
    "电科", "网安", "三十所", "十所", "二十九所", "成飞", "研究院", "研究所",
    "中科院", "中国科学院", "航天", "航空工业", "中核", "中船", "兵器",
    "大数据中心", "信息中心", "数据管理中心",
)

_GLOBAL_EXCLUDE_KWS = (
    "社会招聘", "社招", "社会在职", "在职人员", "公示", "拟聘", "拟录用", "成绩",
    "面试通知", "体检", "考察", "笔试通知", "准考证", "取消", "核减", "延期",
    "递补", "补录名单", "三支一扶", "西部计划", "退役军人", "退役士兵", "定向招聘",
    "教师", "教职员", "教资", "中学", "小学", "幼儿园", "幼师", "辅导员",
    "聘员", "雇员", "聘用人员", "聘用制", "劳务派遣", "辅警", "协管", "治安", "联防", "临聘", "非编",
    "医院", "卫生院", "疾控", "临床", "护理", "医师", "护士", "药剂", "口腔", "医学", "卫生健康发展研究",
    "全球英才", "高层次人才", "领军人才", "运营支持", "柜员", "客户经理", "营销",
    "厨师", "保安", "司机", "保洁", "物业", "实习", "intern",
)

_ORG_ALIASES = (
    ("成方金信", "成方金融信息"),
    ("网联清算", "网联"),
    ("上海黄金交易所", "上金所"),
    ("上海票据交易所", "票交所"),
    ("中国网安", "电科三十所", "三十所"),
)

_CS_SIGNAL_KWS = (
    "计算机", "软件", "信息", "数据", "网络", "安全", "人工智能", "ai",
    "算法", "开发", "研发", "科技", "系统", "云计算", "嵌入式", "通信", "自动化", "电子",
)

# 每日直连的高价值官方公告栏
OFFICIAL_PLAN_PORTALS = [
    {
        "id": "pbc_orgs",
        "name": "央行所属单位招聘平台",
        "url": "https://www.pbc.gov.cn/renshisi/144501/144513/5836227/index.html",
        "url_pattern": "/5836227/",
        "category": "央国企",
        "default_location": "北京/上海",
        "default_exam_time": "测评+面试以通知为准",
        "default_exam_content": "无公共科目（以公告为准）",
        "require_official_bianzhi": False,
        "require_cs_in_body": False,  # 央行所属金融基础设施普遍含科技岗，详情页再核实
        "max_items": 8,
    },
    {
        "id": "gd_hrss",
        "name": "广东人社厅事业单位公开招聘",
        "url": "https://hrss.gd.gov.cn/zwgk/sydwzp/zpgg/index.html",
        "url_pattern": "/sydwzp/zpgg/content/",
        "category": "事业编",
        "default_location": "广东",
        "default_exam_time": "笔试+面试以公告为准",
        "default_exam_content": "事业编笔试+面试",
        "require_official_bianzhi": False,
        "require_cs_in_body": True,
        "max_items": 8,
    },
    {
        "id": "sh_hrss",
        "name": "上海人社局事业单位招聘公告",
        "url": "https://rsj.sh.gov.cn/tzpgg_17408/index.html",
        "url_pattern": "/tzpgg_17408/",
        "category": "事业编",
        "default_location": "上海",
        "default_exam_time": "笔试+面试以公告为准",
        "default_exam_content": "事业编笔试+面试",
        "require_official_bianzhi": False,
        "require_cs_in_body": True,
        "max_items": 8,
    },
    {
        "id": "hp_gov",
        "name": "广州黄埔区公开招聘",
        "url": "https://www.hp.gov.cn/xwzx/tzgg/zpgg/index.html",
        "url_pattern": "/tzgg/zpgg/content/",
        "category": "事业编",
        "default_location": "广州黄埔",
        "default_exam_time": "笔试+面试以公告为准",
        "default_exam_content": "事业编笔试+面试",
        "require_official_bianzhi": True,
        "require_cs_in_body": True,
        "max_items": 6,
    },
    {
        "id": "js_hrss",
        "name": "江苏人社厅事业单位招聘",
        "url": "https://jshrss.jiangsu.gov.cn/col/col57253/index.html",
        "url_pattern": "/art/",
        "category": "事业编",
        "default_location": "江苏",
        "default_exam_time": "笔试+面试以公告为准",
        "default_exam_content": "事业编笔试+面试",
        "require_official_bianzhi": False,
        "require_cs_in_body": True,
        "max_items": 6,
    },
]


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[Tuple[str, str]] = []
        self._href = ""
        self._buf: List[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag.lower() == "a":
            amap = dict(attrs)
            self._href = (amap.get("href") or "").strip()
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._href:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href:
            txt = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if txt:
                self.links.append((txt, self._href))
            self._href = ""
            self._buf = []


def _fetch_html(url: str, timeout: int = 8) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"},
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read(250000)
            cs = resp.headers.get_content_charset() or "utf-8"
            return raw.decode(cs, errors="replace")
    except ssl.SSLError:
        unverified = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=timeout, context=unverified) as resp:
            raw = resp.read(250000)
            cs = resp.headers.get_content_charset() or "utf-8"
            return raw.decode(cs, errors="replace")


def _html_to_text(html: str) -> str:
    cleaned = re.sub(r"<(script|style)[^>]*>[\s\S]*?</\1>", " ", html, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _norm_key(text: str) -> str:
    s = re.sub(r"[（）()【】\[\]·\-—\s,，.。/：:]+", "", (text or "").lower())
    for suffix in (
        "有限责任公司", "股份有限公司", "集团有限公司", "有限公司",
        "2027年度校园招聘公告", "2027年度公开招聘公告", "2027年公开招聘公告",
        "2027届校园招聘", "2027校园招聘", "校园招聘公告", "公开招聘公告", "招聘公告",
    ):
        s = s.replace(suffix, "")
    return s


def _extract_deadline_from_text(text: str) -> Tuple[Optional[str], str]:
    """从公告正文中优先提取报名截止时间，返回 (iso_str, apply_window_hint)。"""
    # 优先匹配明确紧邻“截止 / 至 / 报名时间”的日期
    patterns = [
        r"(?:截止时间为?|报名(?:时间)?[^。；;]{0,24}?至|至)\s*(202[67])\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日(?:[（(][^）)]{1,6}[）)])?\s*(?:(\d{1,2})\s*[:：]\s*(\d{2}))?",
        r"(?:截止时间为?|报名(?:时间)?[^。；;]{0,24}?至|至)\s*(202[67])[-/.](\d{1,2})[-/.](\d{1,2})(?:\s*(\d{1,2})[:：](\d{2}))?",
    ]
    now = now_beijing()
    candidates: List[Tuple[str, str]] = []
    for pat in patterns:
        for m in re.finditer(pat, text):
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            hh = int(m.group(4)) if m.group(4) else 23
            mm = int(m.group(5)) if m.group(5) else 59
            ss = 0 if m.group(4) else 59
            if not (1 <= mo <= 12 and 1 <= d <= 31):
                continue
            date_str = f"{y:04d}-{mo:02d}-{d:02d}"
            dt = parse_beijing_dt(f"{date_str} {hh:02d}:{mm:02d}:{ss:02d}")
            if dt:
                hint = f"至{date_str}" + (f" {hh:02d}:{mm:02d}" if m.group(4) else "")
                candidates.append((dt.isoformat(), hint))

    if candidates:
        # 若有多个报名截止候选，优先取尚未过期且最早的（跳过 2027-07-31 毕业时间）
        valid = [c for c in candidates if not c[0].startswith("2027-07-31") and not c[0].startswith("2027-08-31")]
        pool = valid or candidates
        future = [c for c in pool if (parse_beijing_dt(c[0]) or now) >= now]
        if future:
            future.sort(key=lambda x: x[0])
            return future[0]
        return pool[0]
    return None, "详见官方公告"


def _extract_email(text: str) -> str:
    m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    return m.group(0) if m else ""


def _infer_locations(text: str, default_loc: str) -> str:
    found: List[str] = []
    for city in ("北京", "上海", "深圳", "广州", "杭州", "南京", "苏州", "宁波", "成都", "武汉", "重庆"):
        if city in text and city not in found:
            found.append(city)
    if found:
        return "/".join(found[:4])
    return default_loc


def _clean_announcement_title(raw_title: str) -> str:
    t = re.sub(r"\s+", " ", (raw_title or "").strip())
    t = re.sub(r"关于发布|的公告$|公告$", "", t).strip()
    t = re.sub(r"202[67]年度?(?:校园|公开)招聘$", "", t).strip()
    return t or raw_title[:36]


_LLM_SEM = threading.Semaphore(1)


def _extract_detail_with_llm(
    enricher: AIEnricher,
    title: str,
    body_text: str,
    portal: dict,
    regex_deadline: Optional[str],
    regex_apply: str,
) -> Optional[dict]:
    if not enricher.is_llm_enabled:
        return None
    prompt = (
        "你是2027届计算机硕士校招/事业编筛选助手（用户目标：2027届计算机硕士、无教资、"
        "不要仅限博士、不要中小学教师/医院临床/政府聘员非编/聘用制、不要纯社招）。\n"
        "注意：若公告来自央行所属单位或综合事业单位且具体岗位表在附件/报名链接中未展开，"
        "只要不是纯教师/纯医疗/仅限博士/非编聘用，请保留（keep=true）并在 roles_scale 注明“详见附件岗位表”。\n"
        f"公告标题：{title}\n"
        f"来源栏目：{portal['name']}（默认类别：{portal['category']}）\n"
        f"公告正文节选：\n{body_text[:2800]}\n\n"
        "请只输出严格 JSON，字段如下：\n"
        "{\n"
        '  "keep": true或false（仅限博士/教师编/医院临床/政府聘员聘用制/纯社招/明确完全无计算机岗时为false）,\n'
        '  "name": "精简机构或项目名称（15字内，如：上海票据交易所）",\n'
        '  "category": "央国企"|"央企院所"|"事业编"|"银行春招",\n'
        '  "location": "简洁工作城市，如：上海 或 北京/上海",\n'
        '  "roles_scale": "计算机相关岗位/人数/学历/限报要点（35字内）",\n'
        '  "deadline_date": "YYYY-MM-DD 或 YYYY-MM-DD HH:MM，无明确截止则空字符串",\n'
        '  "apply_window": "简洁报名时间与方式（28字内）",\n'
        '  "exam_time": "考试/笔面试时间（18字内）",\n'
        '  "exam_content": "考试科目/形式（24字内）",\n'
        '  "status_note": "简短备注（14字内，如：今年·央行所属）"\n'
        "}"
    )
    try:
        with _LLM_SEM:
            res = enricher.call_llm(prompt)
        if isinstance(res, dict):
            return res
    except Exception as exc:
        print(f"[PlanUpdater] LLM 摘要降级 ({title[:20]}): {exc}", flush=True)
    return None


def _is_excluded_title(title: str, require_bianzhi: bool = False) -> bool:
    low = (title or "").lower()
    if any(k in low for k in _GLOBAL_EXCLUDE_KWS):
        return True
    if is_phd_only(title=title):
        return True
    if require_bianzhi and not any(k in title for k in ("事业", "编制")):
        return True
    if not any(k in title for k in ("招聘", "招录", "选聘", "招考")):
        return True
    return False


def _crawl_official_portal(
    portal: dict,
    enricher: AIEnricher,
    use_llm: bool,
    llm_budget: List[int],
    curated_items: Optional[List[dict]] = None,
) -> List[dict]:
    found: List[dict] = []
    now = now_beijing()
    try:
        list_html = _fetch_html(portal["url"], timeout=8)
    except Exception as exc:
        print(f"[PlanUpdater] 栏目抓取失败 [{portal['name']}]: {exc}", flush=True)
        return []

    parser = _AnchorParser()
    parser.feed(list_html)
    url_pat = portal.get("url_pattern", "")
    seen_urls = set()
    candidates: List[Tuple[str, str]] = []

    for txt, href in parser.links:
        if len(txt) < 8:
            continue
        full_url = urllib.parse.urljoin(portal["url"], href)
        if url_pat and url_pat not in full_url:
            continue
        if full_url in seen_urls or full_url == portal["url"]:
            continue
        if _is_excluded_title(txt, require_bianzhi=portal.get("require_official_bianzhi", False)):
            continue
        # 优先 2027 或 2026年底新公告
        if not any(k in txt for k in ("2027", "2026")):
            continue
        seen_urls.add(full_url)
        candidates.append((txt, full_url))
        if len(candidates) >= int(portal.get("max_items", 8)):
            break

    for title, url in candidates:
        try:
            detail_html = _fetch_html(url, timeout=8)
            body = _html_to_text(detail_html)
        except Exception:
            continue

        if is_phd_only(title=title, raw_text=body[:1200]):
            continue
        if any(k in body[:400] for k in ("政府聘员", "编外聘用", "劳务派遣")):
            continue
        if portal.get("require_cs_in_body") and not any(k in body.lower() for k in _CS_SIGNAL_KWS):
            continue

        deadline_iso, apply_hint = _extract_deadline_from_text(body)
        if deadline_iso:
            dl_dt = parse_beijing_dt(deadline_iso)
            if dl_dt and dl_dt < now:
                # 已经过期的公告不写入今日自动发现
                continue
        else:
            # 没有明确未来截止时间时，跳过 2026-11 及更早的旧链接
            if re.search(r"/2026(?:0[1-9]|10|11)", url):
                continue

        email = _extract_email(body)
        loc = _infer_locations(f"{title} {body[:600]}", portal["default_location"])
        exam_time = portal["default_exam_time"]
        exam_content = portal["default_exam_content"]
        name = _clean_announcement_title(title)
        if curated_items and _is_duplicate_of_existing({"name": name, "link": url, "is_forecast": False}, curated_items):
            continue
        category = portal["category"]
        roles_scale = "含计算机/信息/科技类岗位（详见公告岗位表）"
        status_note = f"自动检索·{portal['name'][:6]}"

        if use_llm and enricher.is_llm_enabled and llm_budget[0] > 0:
            llm_budget[0] -= 1
            ai = _extract_detail_with_llm(enricher, title, body, portal, deadline_iso, apply_hint)
            if ai:
                if ai.get("keep") is False:
                    continue
                name = (ai.get("name") or name).strip()[:28]
                if ai.get("category") in ("央国企", "央企院所", "事业编", "银行春招"):
                    category = ai["category"]
                loc = (ai.get("location") or loc).strip()[:24]
                roles_scale = (ai.get("roles_scale") or roles_scale).strip()[:64]
                apply_hint = (ai.get("apply_window") or apply_hint).strip()[:48]
                exam_time = (ai.get("exam_time") or exam_time).strip()[:36]
                exam_content = (ai.get("exam_content") or exam_content).strip()[:48]
                if ai.get("status_note"):
                    status_note = f"自动检索·{ai['status_note'].strip()[:18]}"
                if ai.get("deadline_date") and not deadline_iso:
                    parsed_ai_dl = parse_beijing_dt(ai["deadline_date"])
                    if parsed_ai_dl:
                        if parsed_ai_dl < now:
                            continue
                        deadline_iso = parsed_ai_dl.isoformat()

        if deadline_iso:
            time_node = f"{deadline_iso[:10]}截止"
        else:
            time_node = f"{now.strftime('%Y-%m')}新公告"

        item_id = "auto_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
        rec = {
            "id": item_id,
            "time_node": time_node,
            "deadline_at": deadline_iso,
            "is_forecast": False,
            "auto_discovered": True,
            "discovered_at": now.strftime("%Y-%m-%d"),
            "source_portal": portal["name"],
            "name": name,
            "category": category,
            "location": loc,
            "roles_scale": roles_scale,
            "link": url,
            "apply_window": apply_hint,
            "exam_time": exam_time,
            "exam_content": exam_content,
            "status_note": status_note,
            "default_action": "",
        }
        if email:
            rec["apply_email"] = email
        found.append(rec)

    print(f"[PlanUpdater] 官方栏目 [{portal['name']}]: 命中有效新机会 {len(found)} 条", flush=True)
    return found


def _pick_high_match_from_jobs(jobs_path: Path = JOBS_JSON_PATH) -> List[dict]:
    """从主看板 jobs.json 中精选高匹配机会（15家银行春招 / 央行系 / 目标城市核心院所与事业编）。"""
    if not jobs_path.exists():
        return []
    try:
        payload = json.loads(jobs_path.read_text(encoding="utf-8"))
    except Exception:
        return []

    now = now_beijing()
    results: List[dict] = []
    seen_company_cat = set()

    for j in payload.get("jobs", []):
        if j.get("apply_status") not in ("open", "closing_soon"):
            continue
        title = j.get("title") or ""
        company = j.get("company_name") or ""
        batch = j.get("batch") or ""
        summary = j.get("summary") or ""
        note = j.get("cs_eligible_note") or ""
        emp_type = j.get("employer_type") or ""
        locs = j.get("locations") or []
        blob = f"{company} {title} {batch} {summary} {note}"

        if is_phd_only(title=title, raw_text=f"{note} {summary}", education=j.get("education", "")):
            continue
        if any(k in blob.lower() for k in _GLOBAL_EXCLUDE_KWS):
            continue
        if "实习" in batch or "实习" in title:
            continue

        # 判断是否命中 4 条核心高价值赛道之一（银行和院所均限定在目标城市或全国）
        in_target_city = any(any(c in loc for c in _TARGET_CITIES) for loc in locs) or any(
            c in f"{company} {title}" for c in _TARGET_CITIES
        ) or ("全国" in " ".join(locs))
        if not in_target_city:
            continue

        # 排除明显 2026 年度面向社会旧公告（不含 2027/应届/校园）
        if "面向社会" in blob and not any(k in blob for k in ("2027", "应届", "校园")):
            continue

        is_target_bank = any(b in f"{company} {title}" for b in _TARGET_BANKS) and any(
            k in f"{title} {note} {summary}".lower() for k in _CS_SIGNAL_KWS
        )
        is_pbc_infra = any(k in blob for k in _PBC_FIN_INFRA_KWS)
        is_core_institute = (
            emp_type in ("central_soe", "public_institution")
            and any(k in f"{company} {title}" for k in _INSTITUTE_KWS)
        )
        is_target_bianzhi = (
            emp_type == "public_institution"
            and any(k in blob for k in ("事业编", "事业单位", "公开招聘", "统考", "联考"))
            and bool(j.get("deadline_at"))
        )

        if not (is_target_bank or is_pbc_infra or is_core_institute or is_target_bianzhi):
            continue

        # 过滤掉已过期的 deadline_at
        dl = j.get("deadline_at")
        if dl:
            dl_dt = parse_beijing_dt(dl)
            if dl_dt and dl_dt < now:
                continue

        # 避免同一家单位在主看板有 15 个细分岗把日程表刷屏：同一公司+大类合并为 1 条代表项
        if is_target_bank:
            category = "银行春招"
        elif emp_type == "public_institution":
            category = "事业编"
        elif any(k in f"{company} {title}" for k in ("院所", "研究所", "研究院", "电科", "三十所", "十所", "中科院")):
            category = "央企院所"
        else:
            category = "央国企"

        dedup_group = (_norm_key(company), category)
        if dedup_group in seen_company_cat:
            continue
        seen_company_cat.add(dedup_group)

        loc_str = "/".join(locs[:4]) if locs else "详见公告"
        time_node = f"{dl[:10]}截止" if dl else f"{batch}·在招"
        apply_window = f"至{dl[:10]}" if dl else "招满即止 / 见官网"
        exam_time = "笔试+面试" if category in ("银行春招", "事业编") else "测评+面试"
        exam_content = "银行笔试" if category == "银行春招" else ("事业编笔试+面试" if category == "事业编" else "无公共科目（以官网为准）")

        url = j.get("apply_url") or j.get("source_url") or ""
        if not url:
            continue

        rec = {
            "id": "auto_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10],
            "time_node": time_node,
            "deadline_at": dl,
            "is_forecast": False,
            "auto_discovered": True,
            "discovered_at": now.strftime("%Y-%m-%d"),
            "source_portal": j.get("source_name") or "主看板高匹配精选",
            "name": company if len(company) <= 20 else company[:20],
            "category": category,
            "location": loc_str,
            "roles_scale": title[:48],
            "link": url,
            "apply_window": apply_window,
            "exam_time": exam_time,
            "exam_content": exam_content,
            "status_note": f"自动检索·{batch}",
            "default_action": "",
        }
        if j.get("apply_email"):
            rec["apply_email"] = j["apply_email"]
        results.append(rec)

    return results


def _attach_2027_forecast_alerts(curated_items: List[dict], live_pool: List[dict]) -> int:
    """检查 24 条带 * 预测项是否已出现 2027 真实公告，命中则附加 live_2027_alert。"""
    matched_count = 0
    now_str = now_beijing().strftime("%Y-%m-%d")
    rules = [
        ("广东事业单位集中招聘", ("广东", "集中公开招聘", "2027")),
        ("上海事业单位统考", ("上海", "事业单位公开招聘", "2027")),
        ("江苏事业单位统考", ("江苏", "省属事业单位", "2027")),
        ("浙江事业单位统考上半年", ("浙江", "省属事业单位", "2027")),
        ("四川/成都事业单位上半年", ("成都", "事业单位公开招聘", "2027")),
        ("全国事业单位联考上半年", ("事业单位", "联考", "2027")),
        ("招商银行春招", ("招商银行", "春招", "2027")),
        ("上海银行春招", ("上海银行", "春招", "2027")),
        ("杭州银行春招", ("杭州银行", "春招", "2027")),
        ("中信银行春招", ("中信银行", "春招", "2027")),
        ("华夏银行春招", ("华夏银行", "春招", "2027")),
        ("平安银行春招", ("平安银行", "春招", "2027")),
        ("杭州联合银行春招", ("杭州联合", "春招", "2027")),
        ("中国银行春招", ("中国银行", "春招", "2027")),
        ("工商银行春招", ("工商银行", "春招", "2027")),
        ("农业银行春招", ("农业银行", "春招", "2027")),
        ("建设银行春招", ("建设银行", "春招", "2027")),
        ("邮政储蓄银行春招", ("邮储", "春招", "2027")),
        ("兴业银行春招", ("兴业银行", "春招", "2027")),
        ("浙商银行春招", ("浙商银行", "春招", "2027")),
        ("恒丰银行春招", ("恒丰银行", "春招", "2027")),
    ]
    rule_map = dict(rules)

    for item in curated_items:
        if not item.get("is_forecast"):
            continue
        kws = rule_map.get(item.get("name", ""))
        if not kws:
            continue
        for cand in live_pool:
            blob = f"{cand.get('name', '')} {cand.get('roles_scale', '')} {cand.get('time_node', '')} {cand.get('status_note', '')}"
            if all(k in blob for k in kws):
                item["live_2027_alert"] = {
                    "title": f"{cand.get('name')}（{cand.get('time_node')}）",
                    "url": cand.get("link", ""),
                    "detected_at": now_str,
                }
                matched_count += 1
                break
    return matched_count


def _norm_url(url: str) -> str:
    u = (url or "").strip().rstrip("/").lower()
    u = re.sub(r"^https?://", "", u)
    return u


def _same_org_alias(a: str, b: str) -> bool:
    for group in _ORG_ALIASES:
        if any(g in a for g in group) and any(g in b for g in group):
            return True
    return False


def _is_duplicate_of_existing(cand: dict, existing_items: List[dict]) -> bool:
    cand_url = _norm_url(cand.get("link") or "")
    cand_norm = _norm_key(cand.get("name") or "")
    for ex in existing_items:
        ex_url = _norm_url(ex.get("link") or "")
        if cand_url and ex_url and cand_url == ex_url:
            return True
        ex_norm = _norm_key(ex.get("name") or "")
        if cand_norm and ex_norm and (
            cand_norm in ex_norm or ex_norm in cand_norm or _same_org_alias(cand_norm, ex_norm)
        ):
            # 若已有的是预测项且新发现的是今年真实公告，不要当成重复，让它进入自动检索区
            if ex.get("is_forecast") and not cand.get("is_forecast"):
                continue
            return True
    return False


def update_plan(
    plan_path: Path = PLAN_JSON_PATH,
    jobs_path: Path = JOBS_JSON_PATH,
    use_llm: bool = True,
    max_llm: int = 8,
    max_auto_items: int = 20,
    fetch_portals: bool = True,
) -> dict:
    if not plan_path.exists():
        raise FileNotFoundError(f"未找到日程表数据文件: {plan_path}")

    plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
    all_items = plan_data.get("items", [])
    curated_items = [x for x in all_items if not x.get("auto_discovered")]
    prev_auto = [x for x in all_items if x.get("auto_discovered")]

    now = now_beijing()
    enricher = AIEnricher()
    llm_budget = [max(0, max_llm)]

    fresh_auto: List[dict] = []
    if fetch_portals:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [
                pool.submit(_crawl_official_portal, portal, enricher, use_llm, llm_budget, curated_items)
                for portal in OFFICIAL_PLAN_PORTALS
            ]
            for fut in futures:
                try:
                    fresh_auto.extend(fut.result())
                except Exception as exc:
                    print(f"[PlanUpdater] 并发任务异常: {exc}", flush=True)

    jobs_picks = _pick_high_match_from_jobs(jobs_path)
    print(f"[PlanUpdater] 主看板高匹配精选命中: {len(jobs_picks)} 条", flush=True)

    # 合并：官方直连优先，其次主看板高匹配（每次重新评估 prev_auto 也重新过排除词防止旧脏数据残留）
    merged_auto: List[dict] = []
    for cand in [*fresh_auto, *jobs_picks, *prev_auto]:
        blob_check = f"{cand.get('name', '')} {cand.get('roles_scale', '')}".lower()
        if any(k in blob_check for k in _GLOBAL_EXCLUDE_KWS):
            continue
        if "面向社会" in blob_check and not any(k in blob_check for k in ("2027", "应届", "校园")):
            continue
        dl = cand.get("deadline_at")
        if dl:
            dl_dt = parse_beijing_dt(dl)
            if dl_dt and dl_dt < now:
                continue
        if _is_duplicate_of_existing(cand, curated_items):
            continue
        if _is_duplicate_of_existing(cand, merged_auto):
            continue
        merged_auto.append(cand)

    # 排序：有明确截止时间且越临近越靠前，其次官方直连优先，最后按发现日期倒序
    def _sort_key(x: dict) -> tuple:
        has_dl = 0 if x.get("deadline_at") else 1
        dl_str = x.get("deadline_at") or "9999-12-31"
        is_official = 0 if x.get("source_portal") in {p["name"] for p in OFFICIAL_PLAN_PORTALS} else 1
        return (has_dl, dl_str, is_official, x.get("name") or "")

    merged_auto.sort(key=_sort_key)
    merged_auto = merged_auto[:max_auto_items]

    # 检测 24 条预测项是否已有 2027 新公告
    alerts = _attach_2027_forecast_alerts(curated_items, [*fresh_auto, *jobs_picks])

    plan_data["items"] = curated_items + merged_auto
    plan_data["auto_updated_at"] = now.isoformat(timespec="seconds")
    plan_data["auto_stats"] = {
        "curated_count": len(curated_items),
        "auto_count": len(merged_auto),
        "forecast_alerts": alerts,
    }

    plan_path.write_text(json.dumps(plan_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[PlanUpdater] 已更新 {plan_path.name}: 个人整理 {len(curated_items)} 条 + 每日自动检索 {len(merged_auto)} 条（2027预测新公告提醒 {alerts} 条）",
        flush=True,
    )
    return plan_data["auto_stats"]


def main() -> None:
    parser = argparse.ArgumentParser(description="2027 重点日程表每日自动检索更新器")
    parser.add_argument("--no-llm", action="store_true", help="禁用 LLM 摘要，仅用规则提取")
    parser.add_argument("--no-fetch", action="store_true", help="跳过官方栏目抓取，仅从 jobs.json 精选")
    parser.add_argument("--max-llm", type=int, default=8, help="单次最多调用 LLM 摘要的公告数")
    parser.add_argument("--max-auto", type=int, default=20, help="自动检索区最多保留条数")
    args = parser.parse_args()

    update_plan(
        use_llm=not args.no_llm,
        max_llm=args.max_llm,
        max_auto_items=args.max_auto,
        fetch_portals=not args.no_fetch,
    )


if __name__ == "__main__":
    main()
