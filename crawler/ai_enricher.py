"""AI 招聘公告清洗与结构化提取器（对接 OpenAI 兼容 API，默认指向 newapi.dragon3api.com/v1）。"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from crawler.config import HTTP_TIMEOUT_SECONDS, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
from crawler.employer_classifier import EmployerClassifier, VALID_EMPLOYER_TYPES
from crawler.models import JobRecord
from crawler.status_engine import VALID_APPLY_METHODS, VALID_DEADLINE_TYPES, parse_beijing_dt

SYSTEM_PROMPT = """你是一位严谨的中国高校计算机专业校园招聘信息审核与结构化提取专家。
请从用户提供的招聘公告原文中，精准提取结构化 JSON，不要编造未出现的信息。

严格要求：
1. employer_type 必须是以下 6 个枚举之一：
   - "central_soe" (央企，如国家电网、三大运营商、四大行总行、航天军工、中石油等)
   - "local_soe" (地方国企/省市属国企/城商行/数字集团等)
   - "public_institution" (事业单位/科研院所/高校/政府直属信息中心等)
   - "private" (私企/民企/互联网公司/AI创业公司等)
   - "foreign" (外企/外资研发中心)
   - "other" (其他/新型研发机构/合资等)
2. is_cs_eligible：计算机科学与技术、软件工程、网络空间安全、人工智能、大数据、电子信息等 CS 相关专业是否可以投递（boolean）。
3. apply_method 必须是 "online" | "email" | "wechat" | "notice_only" 之一。
4. deadline_type 必须是 "exact"（明确截止日期） | "rolling"（招满即止/长期有效） | "batch"（分批滚动）之一。
5. deadline_at / apply_start_at 请输出 ISO8601 北京时间字符串，例如 "2027-03-31T18:00:00+08:00"；若原文未明确写明则输出 null。
6. 仅输出合法 JSON 对象，不要包含 Markdown 代码块之外的多余解释。

JSON Schema:
{
  "company_name": "string",
  "employer_type": "central_soe|local_soe|public_institution|private|foreign|other",
  "employer_tags": ["string"],
  "title": "string",
  "batch": "如 2027春招提前批 / 2027春招 / 2027提前批 / 2027秋招补录 / 2027校招 / 2027/28实习",
  "directions": ["后端", "前端", "算法", "安全", "数据", "测试", "客户端", "嵌入式", "通用科技"],
  "is_cs_eligible": true,
  "cs_eligible_note": "简洁说明专业与学历要求",
  "locations": ["北京", "上海"],
  "apply_method": "online|email|wechat|notice_only",
  "apply_url": "string",
  "apply_email": "string",
  "email_subject_tpl": "string",
  "apply_start_at": "ISO8601 or null",
  "deadline_at": "ISO8601 or null",
  "deadline_type": "exact|rolling|batch",
  "summary": "不超过90字的3要点摘要（面向CS校招生）"
}"""

MULTI_JOB_SYSTEM_PROMPT = """你是一位中国高校计算机专业校园招聘信息提取专家。
用户会粘贴一整篇招聘公众号汇总文章或小红书招聘合集帖（里面可能包含 1 家到 20 家不同的企业/单位）。
请你把其中**计算机专业及相关理工科可以投递**的每一个校园招聘/实习机会，拆解为 JSON 对象数组返回：

规则：
1. 仅输出合法 JSON：{"jobs": [ ... ]}，不要输出任何额外解释。
2. 过滤掉明显与计算机/软件/数据/AI/硬件/通用科技无关的纯文职岗位（如纯财务、纯销售、厨师）。
3. 每个元素必须遵循字段规范：
   - company_name, employer_type (central_soe|local_soe|public_institution|private|foreign|other),
   - employer_tags (字符串数组), title, batch (如 2027春招 / 2027/28实习),
   - directions (字符串数组), is_cs_eligible (boolean), cs_eligible_note,
   - locations (简洁城市名数组，如 ["北京","上海"]，未写明则 []),
   - apply_method (online|email|wechat|notice_only), apply_url, apply_email, email_subject_tpl,
   - apply_start_at (ISO8601 或 null), deadline_at (ISO8601 或 null), deadline_type (exact|rolling|batch),
   - summary (不超过80字摘要)。
4. 严禁编造原文中没有出现的网址、邮箱或截止日期。"""

_CS_KEYWORDS = (
    "计算机", "软件", "网络空间安全", "网络安全", "信息安全", "人工智能",
    "数据科学", "大数据", "电子信息", "通信工程", "通信", "自动化", "后端", "前端",
    "算法", "测开", "测试", "运维", "研发", "开发", "架构", "工程", "金融科技",
    "信息化", "智慧", "云计算", "半导体", "芯片", "机器人", "具身智能", "游戏",
    "智能硬件", "互联网", "数据", "科技", "银行", "保险", "中核", "电网", "兵器",
    "交建", "航天", "航空", "电科", "IT", "AI", "ML", "LLM", "SWE", "不限专业",
)

_DIRECTION_KEYWORDS = {
    "后端": ("后端", "java", "go", "golang", "c++", "服务端", "开发工程师", "系统开发"),
    "前端": ("前端", "web", "react", "vue", "typescript", "javascript"),
    "算法": ("算法", "大模型", "llm", "nlp", "cv", "机器学习", "深度学习", "ai"),
    "数据": ("数据", "数仓", "etl", "数据分析", "大数据", "数据库"),
    "安全": ("安全", "渗透", "网安", "信息安全", "攻防"),
    "测开": ("测试", "测开", "qa", "质量保障"),
    "客户端": ("客户端", "android", "ios", "鸿蒙", "flutter"),
    "嵌入式": ("嵌入式", "驱动", "芯片", "fpga", "单片机", "硬件"),
    "运维/云": ("运维", "sre", "云计算", "devops", "网络工程", "基础设施"),
    "通用科技": ("金融科技", "信息化", "管培", "数智", "科技岗", "综合技术"),
}


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        try:
            obj = json.loads(match.group(0))
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None


class AIEnricher:
    def __init__(
        self,
        base_url: str = LLM_BASE_URL,
        api_key: str = LLM_API_KEY,
        model: str = LLM_MODEL,
        classifier: Optional[EmployerClassifier] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.classifier = classifier or EmployerClassifier()

    @property
    def is_llm_enabled(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    def call_llm(self, raw_text: str, source_url: str = "") -> Dict[str, Any]:
        """直接通过标准库调用 OpenAI 兼容 /chat/completions 接口。"""
        if not self.is_llm_enabled:
            raise RuntimeError("未配置 LLM_API_KEY 或 LLM_MODEL，请先在 .env 中填写。")

        endpoint = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"来源链接：{source_url or '无'}\n\n招聘公告原文：\n{raw_text[:6000]}",
                },
            ],
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "User-Agent": "Baofulc2027-JobCrawler/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=max(30, HTTP_TIMEOUT_SECONDS * 2)) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"LLM API 返回 HTTP {exc.code}: {detail}") from exc

        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError(f"LLM 响应缺少 choices 字段: {body}")
        content = choices[0].get("message", {}).get("content", "")
        parsed = _extract_json_object(content)
        if not parsed:
            raise RuntimeError(f"无法从模型输出解析 JSON: {content[:300]}")
        return parsed

    def extract_multiple_jobs(
        self,
        raw_text: str,
        source_url: str = "",
        source_name: str = "公众号/小红书收录",
    ) -> List[JobRecord]:
        """将包含多个招聘项目的公众号汇总长文或小红书合集帖拆解为多条结构化 JobRecord。"""
        if not self.is_llm_enabled:
            single = JobRecord(
                company_name="",
                title="",
                source_url=source_url or "https://zhaopin.baofulc2027.top",
                source_name=source_name,
                raw_text=raw_text,
            )
            return [self.heuristic_extract(single)]

        endpoint = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": MULTI_JOB_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"原帖/文章链接：{source_url or '无'}\n\n正文内容：\n{raw_text[:10000]}",
                },
            ],
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "User-Agent": "Baofulc2027-JobCrawler/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=max(45, HTTP_TIMEOUT_SECONDS * 3)) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError(f"LLM 响应缺少 choices 字段: {body}")
        content = choices[0].get("message", {}).get("content", "")
        parsed = _extract_json_object(content)
        if not parsed or not isinstance(parsed.get("jobs"), list):
            raise RuntimeError(f"模型未返回合法的 jobs 数组: {content[:300]}")

        results: List[JobRecord] = []
        for item in parsed["jobs"]:
            if not isinstance(item, dict):
                continue
            draft = JobRecord(
                company_name=str(item.get("company_name") or "").strip(),
                title=str(item.get("title") or "").strip(),
                source_url=str(item.get("source_url") or source_url or item.get("apply_url") or "").strip(),
                source_name=source_name,
                raw_text=json.dumps(item, ensure_ascii=False),
            )
            self._apply_llm_result(draft, item)
            if draft.company_name and draft.title and draft.is_cs_eligible:
                if not draft.source_url:
                    draft.source_url = draft.apply_url or source_url or "https://zhaopin.baofulc2027.top"
                results.append(draft.finalize())
        return results

    def heuristic_extract(self, job: JobRecord) -> JobRecord:
        """无 LLM 密钥时的零依赖规则兜底：字典分类 + 关键词打标签 + 正则提取标题/地点/邮箱/日期。"""
        raw = (job.raw_text or "").strip()
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]

        # 粘贴原文且未填标题/单位名时，自动从首行与常见字段抽取
        if not job.title and lines:
            job.title = lines[0][:80]
        if not job.company_name and lines:
            first_line = re.sub(r"^[\[【(（][^\]】)）]+[\]】)）]\s*", "", lines[0]).strip()
            comp_guess = re.split(r"公开招聘|校园招聘|招聘公告|招聘启事|春招|秋招|202\d", first_line)[0].strip(" ：:|-—")
            job.company_name = comp_guess[:32] or first_line[:24]

        text = f"{job.company_name} {job.title} {job.summary} {raw}"
        lower = text.lower()

        canonical, emp_type, tags = self.classifier.classify(
            job.company_name, raw_text=text, hint_type=job.employer_type if job.employer_type != "other" else ""
        )
        job.company_name = canonical
        job.employer_type = emp_type
        if not job.employer_tags:
            job.employer_tags = tags

        # 计算机相关性判断
        if not any(kw.lower() in lower for kw in _CS_KEYWORDS):
            job.is_cs_eligible = False
            job.cs_eligible_note = "未检测到明显计算机相关关键词，建议人工复核"
        else:
            job.is_cs_eligible = True
            major_m = re.search(r"(?:专业要求|招聘专业|专业)[：:]\s*([^\n。；;]{4,80})", raw)
            if major_m:
                job.cs_eligible_note = major_m.group(1).strip()

        # 工作地点提取
        if not job.locations:
            loc_m = re.search(r"(?:工作地点|工作城市|招聘地点|地点)[：:]\s*([^\n。；;]{2,40})", raw)
            if loc_m:
                locs = [
                    x.strip().rstrip("市")
                    for x in re.split(r"[,，、/\s]+", loc_m.group(1).strip())
                    if x.strip()
                ]
                job.locations = locs[:8]

        # 方向标签补全
        if not job.directions:
            found_dirs: List[str] = []
            for label, kws in _DIRECTION_KEYWORDS.items():
                if any(k in lower for k in kws):
                    found_dirs.append(label)
            job.directions = found_dirs[:4] or ["通用科技"]

        # 邮箱与邮件主题模板提取
        if not job.apply_email:
            email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
            if email_match:
                job.apply_email = email_match.group(0)
                if not job.apply_url or job.apply_url == job.source_url:
                    job.apply_method = "email"
        if not job.email_subject_tpl:
            subj_m = re.search(r"(?:邮件主题|主题)[^\n“\"『《]{0,8}[“\"『《]([^”\"』》\n]{4,60})[”\"』》]", raw)
            if subj_m:
                job.email_subject_tpl = subj_m.group(1).strip()

        # 截止日期正则提取（支持“截止时间：...”、“于 YYYY年M月D日HH:MM前”等写法）
        if not job.deadline_at:
            date_patterns = (
                r"(?:截止|报名截至|截至)[^\d]{0,12}(20\d{2}[年/\-]\d{1,2}[月/\-]\d{1,2}日?(?:\s*\d{1,2}:\d{2})?)",
                r"(?:请于|于)\s*(20\d{2}[年/\-]\d{1,2}[月/\-]\d{1,2}日?(?:\s*\d{1,2}:\d{2})?)\s*前",
            )
            for pat in date_patterns:
                date_match = re.search(pat, text)
                if date_match:
                    raw_dt = date_match.group(1)
                    parsed_dt = parse_beijing_dt(raw_dt)
                    job.deadline_at = parsed_dt.isoformat(timespec="seconds") if parsed_dt else raw_dt
                    job.deadline_type = "exact"
                    break

        if not job.summary and raw:
            compact = re.sub(r"\s+", " ", raw)
            job.summary = compact[:90]

        return job.finalize()

    def enrich_job(self, job: JobRecord, use_llm: bool = True) -> JobRecord:
        """优先结合 LLM + 权威字典库丰富岗位字段；未配密钥时自动降级规则提取。"""
        if use_llm and self.is_llm_enabled and (job.raw_text or not job.summary):
            try:
                raw_input = job.raw_text or f"单位：{job.company_name}\n标题：{job.title}\n说明：{job.summary}"
                extracted = self.call_llm(raw_input, source_url=job.source_url)
                self._apply_llm_result(job, extracted)
                return job.finalize()
            except Exception as exc:
                print(f"[AIEnricher] LLM 提取失败，已降级为规则模式 ({job.title}): {exc}")

        return self.heuristic_extract(job)

    def _apply_llm_result(self, job: JobRecord, data: Dict[str, Any]) -> None:
        company_name = str(data.get("company_name") or job.company_name).strip()
        hint_type = str(data.get("employer_type") or "").strip()
        if hint_type not in VALID_EMPLOYER_TYPES:
            hint_type = ""

        canonical, emp_type, dict_tags = self.classifier.classify(
            company_name, raw_text=job.raw_text, hint_type=hint_type
        )
        job.company_name = canonical
        job.employer_type = emp_type

        llm_tags = [str(t).strip() for t in (data.get("employer_tags") or []) if str(t).strip()]
        merged_tags = list(dict.fromkeys([*dict_tags, *llm_tags]))
        job.employer_tags = merged_tags[:5]

        if data.get("title"):
            job.title = str(data["title"]).strip()
        if data.get("batch"):
            job.batch = str(data["batch"]).strip()
        if isinstance(data.get("directions"), list) and data["directions"]:
            job.directions = [str(d).strip() for d in data["directions"] if str(d).strip()][:5]
        if isinstance(data.get("is_cs_eligible"), bool):
            job.is_cs_eligible = data["is_cs_eligible"]
        if data.get("cs_eligible_note"):
            job.cs_eligible_note = str(data["cs_eligible_note"]).strip()
        if isinstance(data.get("locations"), list) and data["locations"]:
            job.locations = [str(loc).strip() for loc in data["locations"] if str(loc).strip()][:8]

        method = str(data.get("apply_method") or "").strip()
        if method in VALID_APPLY_METHODS:
            job.apply_method = method
        if data.get("apply_url"):
            job.apply_url = str(data["apply_url"]).strip()
        if data.get("apply_email"):
            job.apply_email = str(data["apply_email"]).strip()
        if data.get("email_subject_tpl"):
            job.email_subject_tpl = str(data["email_subject_tpl"]).strip()

        if data.get("apply_start_at"):
            job.apply_start_at = str(data["apply_start_at"]).strip()
        if data.get("deadline_at"):
            job.deadline_at = str(data["deadline_at"]).strip()
        dtype = str(data.get("deadline_type") or "").strip()
        if dtype in VALID_DEADLINE_TYPES:
            job.deadline_type = dtype
        if data.get("summary"):
            job.summary = str(data["summary"]).strip()
