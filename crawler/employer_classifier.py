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
            "研究所",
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
            "中核",
            "国家电投",
            "国家能源",
            "国能",
            "华能",
            "华电",
            "大唐",
            "三峡",
            "中国移动",
            "中国电信",
            "中国联通",
            "中国石化",
            "中国石油",
            "中国海油",
            "中国航天",
            "中国航空",
            "中国兵器",
            "中国兵装",
            "中国电科",
            "中国电子",
            "中国船舶",
            "中国中车",
            "中国建筑",
            "中国交建",
            "中国铁建",
            "中国中铁",
            "中远海运",
            "招商局",
            "招商船舶",
            "中国矿产资源",
            "中国对外贸易中心",
            "中国长城资产",
            "中国银河证券",
            "中金公司",
            "新华保险",
            "中国联合重型燃气轮机",
            "中国人保",
            "中国太平",
            "中国人寿",
            "中信",
            "光大",
            "工商银行",
            "农业银行",
            "中国银行",
            "建设银行",
            "交通银行",
            "邮储银行",
            "国家开发银行",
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
            "港务",
            "货箱码头",
            "水务集团",
            "数字集团",
            "数据集团",
            "城商行",
            "农商行",
            "厦门银行",
            "杭州银行",
            "北京银行",
            "上海银行",
            "宁波银行",
            "江苏银行",
            "国信证券",
            "长江证券",
            "海通证券",
            "国泰君安",
            "华泰证券",
            "广发证券",
            "申万宏源",
            "招商证券",
            "研究院",
            "中兴",
            "长安汽车",
            "海康",
            "北汽",
            "上汽",
            "广汽",
            "奇瑞",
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
            "Bosch",
            "博世",
            "大陆集团",
            "西门子",
            "Siemens",
            "高通",
            "Qualcomm",
            "英特尔",
            "英伟达",
            "思科",
            "Cisco",
            "花旗",
            "摩根",
            "汇丰",
            "渣打",
            "发那科",
            "戴尔",
            "惠普",
            "索尼",
            "三星",
            "松下",
            "施耐德",
            "霍尼韦尔",
            "爱立信",
            "诺基亚",
        ),
    ),
    (
        "private",
        (
            "民企",
            "私企",
            "民营",
            "互联网",
            "百度",
            "滴滴",
            "哔哩哔哩",
            "B站",
            "网易",
            "京东",
            "快手",
            "拼多多",
            "携程",
            "小米",
            "OPPO",
            "vivo",
            "大疆",
            "蔚来",
            "小鹏",
            "理想",
            "比亚迪",
            "宁德时代",
            "顺丰",
            "360",
            "金山",
            "搜狐",
            "新浪",
            "微博",
            "知乎",
            "得物",
            "蚂蚁",
            "商汤",
            "旷视",
            "科大讯飞",
            "传音",
            "东方财富",
            "富途",
            "泰康",
            "Soul",
            "海柔创新",
            "图达通",
            "DolphinDB",
            "红茶移动",
            "影石",
            "宇树",
            "游戏",
            "大模型",
            "具身智能",
            "机器人",
            "独角兽",
            "上市公司",
            "创业公司",
            "科技有限公司",
            "网络科技有限公司",
            "信息技术有限公司",
            "软件",
            "数据",
            "微电子",
            "半导体",
            "芯片",
            "汽车",
            "科技",
            "智能",
            "控股",
            "创新",
            "移动",
            "网络",
            "电子",
            "通信",
            "能源",
            "光电",
            "新材料",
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

        # 3. 外部（如 AI）传入有效明确类型则优先采用（other 不直接采纳，继续按规则归类）
        if hint_type in VALID_EMPLOYER_TYPES and hint_type != "other":
            return clean_name, hint_type, [EMPLOYER_TYPE_LABELS[hint_type]]

        # 4. 关键词启发式兜底
        combined = f"{clean_name} {raw_text}"
        combined_lower = combined.lower()
        for emp_type, keywords in _KEYWORD_RULES:
            for kw in keywords:
                if kw.lower() in combined_lower:
                    return clean_name, emp_type, [EMPLOYER_TYPE_LABELS[emp_type]]

        # 5. 默认兜底：非央企/国企/事业单位/外企的商业企业一律归为私企/民企
        return clean_name, "private", [EMPLOYER_TYPE_LABELS["private"]]
