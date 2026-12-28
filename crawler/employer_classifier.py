"""企业/单位性质分类器：字典权威匹配优先，关键词规则兜底。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

from crawler.config import EMPLOYER_DICT_PATH

EMPLOYER_TYPE_LABELS: Dict[str, str] = {
    "central_soe": "央企",
    "local_soe": "国企",
    "public_institution": "事业单位",
    "private": "私企/民企",
    "foreign": "外企",
    "other": "其他",
}

VALID_EMPLOYER_TYPES = tuple(EMPLOYER_TYPE_LABELS.keys())

_KEYWORD_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    (
        "public_institution",
        (
            "事业单位",
            "事业编制",
            "编内",
            "科研院所",
            "中国科学院",
            "中科院",
            "大学",
            "学院",
            "气象局",
            "地震局",
            "疾控中心",
            "信息中心",
            "大数据中心",
            "医院",
        ),
    ),
    (
        "central_soe",
        (
            "央企",
            "中央企业",
            "国家电网",
            "南方电网",
            "中国移动",
            "中国电信",
            "中国联通",
            "中国石化",
            "中国石油",
            "中国海油",
            "中国航天",
            "中国航空",
            "中国电科",
            "中国船舶",
            "中国中车",
            "中国建筑",
            "中国铁建",
            "中国中铁",
            "工商银行",
            "农业银行",
            "中国银行",
            "建设银行",
            "交通银行",
            "邮储银行",
        ),
    ),
    (
        "local_soe",
        (
            "国企",
            "国有独资",
            "省属国企",
            "市属国企",
            "国资委",
            "城投",
            "产投",
            "交投",
            "水务集团",
            "数字集团",
            "数据集团",
            "城商行",
            "农商行",
        ),
    ),
    (
        "foreign",
        (
            "外企",
            "外资",
            "Microsoft",
            "Amazon",
            "Google",
            "Apple",
            "Intel",
            "AMD",
            "NVIDIA",
            "SAP",
            "IBM",
            "Oracle",
            "Tesla",
            "PayPal",
            "eBay",
            "Shopee",
            "Grab",
        ),
    ),
    (
        "private",
        (
            "民企",
            "私企",
            "民营",
            "互联网",
            "独角兽",
            "上市公司",
            "创业公司",
            "科技有限公司",
            "网络科技有限公司",
            "信息技术有限公司",
        ),
    ),
]


class EmployerClassifier:
    def __init__(self, dict_path: Path = EMPLOYER_DICT_PATH) -> None:
        self._entries: List[dict] = []
        self._lookup: Dict[str, dict] = {}
        if dict_path.exists():
            data = json.loads(dict_path.read_text(encoding="utf-8"))
            self._entries = data.get("employers", [])
            for item in self._entries:
                names = [item["canonical"], *item.get("aliases", [])]
                for name in names:
                    self._lookup[name.strip().lower()] = item

    def classify(
        self,
        company_name: str,
        raw_text: str = "",
        hint_type: str = "",
    ) -> Tuple[str, str, List[str]]:
        """返回 (标准化企业名, employer_type, tags)。"""
        clean_name = (company_name or "").strip()
        lower_name = clean_name.lower()

        # 1. 精确命中字典
        if lower_name in self._lookup:
            entry = self._lookup[lower_name]
            return entry["canonical"], entry["employer_type"], list(entry.get("tags", []))

        # 2. 子串包含命中字典（例如 "中国移动研究院2027校招" 命中 "中国移动研究院"）
        for alias_key, entry in self._lookup.items():
            if len(alias_key) >= 2 and alias_key in lower_name:
                return clean_name or entry["canonical"], entry["employer_type"], list(entry.get("tags", []))

        # 3. 外部（如 AI）传入有效类型则优先采用
        if hint_type in VALID_EMPLOYER_TYPES:
            return clean_name, hint_type, [EMPLOYER_TYPE_LABELS[hint_type]]

        # 4. 关键词启发式兜底
        combined = f"{clean_name} {raw_text}"
        combined_lower = combined.lower()
        for emp_type, keywords in _KEYWORD_RULES:
            for kw in keywords:
                if kw.lower() in combined_lower:
                    return clean_name, emp_type, [EMPLOYER_TYPE_LABELS[emp_type]]

        return clean_name, "other", ["其他"]
