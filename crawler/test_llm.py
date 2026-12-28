"""独立实验脚本：测试 https://newapi.dragon3api.com/v1 的招聘公告 AI 清洗效果。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawler.ai_enricher import AIEnricher
from crawler.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

SAMPLE_NOTICE = """
【2027届校园招聘】某省大数据发展管理局直属省大数据中心公开招聘公告
单位性质：省属公益一类事业单位，纳入事业编制管理。
招聘岗位：数据架构工程师（2名）、网络安全运维工程师（2名）。
专业要求：计算机科学与技术、软件工程、网络空间安全、数据科学与大数据技术、电子信息类全日制硕士研究生及以上。
工作地点：南京市。
报名方式：请于2027年3月25日17:00前将个人简历与成绩单发送至 campus@jsdata-center.gov.cn，邮件主题请注明“2027校招-岗位-姓名-学校”。
原公告地址：https://example.gov.cn/notice/2027-cs
""".strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="测试 OpenAI 兼容接口（newapi.dragon3api.com/v1）的岗位提取效果")
    parser.add_argument("--base-url", default=LLM_BASE_URL, help="API Base URL")
    parser.add_argument("--api-key", default=LLM_API_KEY, help="API Key（建议写在 .env 中，不要提交到仓库）")
    parser.add_argument("--model", default=LLM_MODEL, help="模型名称")
    parser.add_argument("--text", default=SAMPLE_NOTICE, help="待测试的招聘公告原文")
    args = parser.parse_args()

    if not args.api_key or not args.model:
        print("请先在根目录 .env 中配置 LLM_API_KEY 和 LLM_MODEL，或通过命令行传入 --api-key 和 --model。")
        print(f"当前默认接口: {args.base_url}")
        sys.exit(1)

    enricher = AIEnricher(base_url=args.base_url, api_key=args.api_key, model=args.model)
    result = enricher.call_llm(args.text, source_url="https://example.gov.cn/notice/2027-cs")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
