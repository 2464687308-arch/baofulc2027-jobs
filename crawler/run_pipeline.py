"""自动更新主管道：采集 -> 字典/AI清洗 -> 去重入库 -> 链接保活巡检 -> 静态站点与 RSS 导出。"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import sys
from pathlib import Path
from typing import List

# 允许直接 `python crawler/run_pipeline.py` 运行
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawler.ai_enricher import AIEnricher
from crawler.config import SOURCES_CONFIG_PATH
from crawler.link_checker import check_url_availability
from crawler.models import JobRecord
from crawler.status_engine import is_phd_only
from crawler.sources.ats_public import fetch_greenhouse_jobs, fetch_lever_jobs
from crawler.sources.beisen_zhiye import fetch_beisen_jobs
from crawler.sources.ccb_job import fetch_ccb_jobs
from crawler.sources.html_list import fetch_html_list
from crawler.sources.json_feed import fetch_json_feed
from crawler.sources.manual_import import fetch_manual_jobs
from crawler.sources.markdown_table import fetch_markdown_table
from crawler.sources.rss_atom import fetch_rss_feed
from crawler.sources.seed_demo import fetch_demo_jobs
from crawler.storage import JobStorage


def load_enabled_sources() -> List[dict]:
    if not SOURCES_CONFIG_PATH.exists():
        return []
    cfg = json.loads(SOURCES_CONFIG_PATH.read_text(encoding="utf-8"))
    return [s for s in cfg.get("sources", []) if s.get("enabled")]


def run_pipeline(
    seed_demo: bool = False,
    clear_demo: bool = False,
    fetch_sources: bool = True,
    use_llm: bool = True,
    max_llm_calls: int = 20,
    check_links: bool = False,
    max_check_links: int = 80,
    sync_supabase: bool = False,
) -> dict:
    storage = JobStorage()
    restored = storage.bootstrap_from_json()
    if restored:
        print(f"[Pipeline] 从已有 site/data/jobs.json 恢复历史岗位: {restored} 条")

    purged_phd = storage.purge_phd_only_jobs()
    if purged_phd:
        print(f"[Pipeline] 已自动剔除历史库中仅限博士岗位: {purged_phd} 条")

    if clear_demo:
        removed = storage.delete_by_source("示例数据源(可替换)")
        if removed:
            print(f"[Pipeline] 已清理演示数据: {removed} 条")

    existing_keys = storage.existing_dedup_keys()
    enricher = AIEnricher()
    collected: List[JobRecord] = []

    if seed_demo:
        demo_jobs = fetch_demo_jobs()
        collected.extend(demo_jobs)
        storage.log_crawl("demo_seed", len(demo_jobs), len(demo_jobs), "ok")
        print(f"[Pipeline] 已加载内置演示岗位: {len(demo_jobs)} 条")

    # 始终读取人工精选/补充文件
    manual_jobs = fetch_manual_jobs()
    if manual_jobs:
        collected.extend(manual_jobs)
        storage.log_crawl("manual_jobs", len(manual_jobs), len(manual_jobs), "ok")
        print(f"[Pipeline] 已加载手工精选岗位: {len(manual_jobs)} 条")

    if fetch_sources:
        for src in load_enabled_sources():
            src_name = src.get("name", "未命名源")
            src_type = src.get("type", "").lower()
            try:
                if src_type == "rss":
                    batch = fetch_rss_feed(src)
                    if src.get("multi_job_ai") and enricher.is_llm_enabled:
                        expanded: List[JobRecord] = []
                        for art in batch[: int(src.get("max_articles", 5))]:
                            try:
                                expanded.extend(
                                    enricher.extract_multiple_jobs(
                                        art.raw_text, source_url=art.source_url, source_name=src_name
                                    )
                                )
                            except Exception as exc:
                                print(f"[Pipeline] 公众号文章拆解失败 ({art.title[:24]}): {exc}")
                        batch = expanded
                elif src_type == "json":
                    batch = fetch_json_feed(src)
                elif src_type == "markdown_table":
                    batch = fetch_markdown_table(src)
                elif src_type == "greenhouse":
                    batch = fetch_greenhouse_jobs(src)
                elif src_type == "lever":
                    batch = fetch_lever_jobs(src)
                elif src_type == "beisen":
                    batch = fetch_beisen_jobs(src)
                elif src_type == "ccb_job":
                    batch = fetch_ccb_jobs(src)
                elif src_type == "html_list":
                    batch = fetch_html_list(src)
                else:
                    print(f"[Pipeline] 跳过未知数据源类型: {src_type} ({src_name})")
                    continue
                collected.extend(batch)
                storage.log_crawl(src_name, len(batch), len(batch), "ok")
                print(f"[Pipeline] 抓取成功 [{src_name}]: {len(batch)} 条")
            except Exception as exc:
                storage.log_crawl(src_name, 0, 0, "error", str(exc))
                print(f"[Pipeline] 抓取失败 [{src_name}]: {exc}")

    # 增量 AI / 规则清洗：只对数据库中尚不存在的新岗位并发调用 LLM，并限制单次调用上限控制耗时与成本
    llm_active = use_llm and enricher.is_llm_enabled and max_llm_calls > 0
    print(
        f"[Pipeline] 清洗模式: {'增量并发 LLM + 字典库（单次上限 ' + str(max_llm_calls) + ' 条）' if llm_active else '规则 + 字典库'}",
        flush=True,
    )
    llm_jobs: List[JobRecord] = []
    rule_jobs: List[JobRecord] = []
    for job in collected:
        job.finalize()
        is_new = job.dedup_key not in existing_keys
        if llm_active and is_new and len(llm_jobs) < max_llm_calls:
            llm_jobs.append(job)
        else:
            rule_jobs.append(job)

    enriched: List[JobRecord] = [enricher.enrich_job(j, use_llm=False) for j in rule_jobs]
    if llm_jobs:
        print(f"[Pipeline] 正在并发调用大模型清洗新增岗位: {len(llm_jobs)} 条...", flush=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            llm_results = list(pool.map(lambda j: enricher.enrich_job(j, use_llm=True), llm_jobs))
        enriched.extend(llm_results)
        print(f"[Pipeline] 大模型清洗完成: {len(llm_results)} 条", flush=True)

    # 剔除仅限博士/博士后的岗位
    before_phd_filter = len(enriched)
    enriched = [
        j
        for j in enriched
        if not is_phd_only(
            title=j.title,
            raw_text=f"{j.cs_eligible_note} {j.summary} {j.raw_text}",
            education=j.education,
        )
    ]
    skipped_phd = before_phd_filter - len(enriched)
    if skipped_phd:
        print(f"[Pipeline] 已过滤仅限博士/博士后岗位: {skipped_phd} 条")

    upserted = storage.upsert_jobs(enriched)
    print(f"[Pipeline] 入库/更新岗位: {upserted} 条")

    checked_count = 0
    closed_by_probe = 0
    if check_links:
        active_jobs = [
            j
            for j in storage.list_jobs(only_cs_eligible=False)
            if j["apply_status"] in ("open", "closing_soon", "unknown") and j["apply_url"]
        ]
        # 优先轮巡最久未核验的岗位，并发探测大幅缩短耗时
        active_jobs.sort(key=lambda x: x.get("last_verified_at") or "")
        probe_targets = active_jobs[: max(0, max_check_links)]
        print(f"[LinkChecker] 开始 16 并发轮巡链接: {len(probe_targets)} / {len(active_jobs)} 条...", flush=True)
        with ThreadPoolExecutor(max_workers=16) as pool:
            probe_results = list(
                pool.map(lambda j: (j, check_url_availability(j["apply_url"], timeout=6)), probe_targets)
            )
        for j, (is_alive, reason) in probe_results:
            storage.mark_link_result(j["dedup_key"], is_alive=is_alive, closed_reason=reason)
            checked_count += 1
            if not is_alive:
                closed_by_probe += 1
                print(f"[LinkChecker] 发现失效链接并已标记关闭: {j['company_name']} - {j['title']} ({reason})", flush=True)
        print(f"[Pipeline] 链接巡检完成: 检查 {checked_count} 条，新标记关闭 {closed_by_probe} 条", flush=True)

    payload = storage.export_static_site_data()
    print(f"[Pipeline] 已生成静态数据 site/data/jobs.json（共 {payload['total']} 条 CS 可投岗位）及 rss.xml / sitemap.xml")

    synced = 0
    if sync_supabase:
        synced = storage.sync_to_supabase()
        print(f"[Pipeline] 已同步至 Supabase: {synced} 条")

    return {
        "collected": len(collected),
        "upserted": upserted,
        "exported": payload["total"],
        "checked_links": checked_count,
        "closed_by_probe": closed_by_probe,
        "synced_supabase": synced,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="计算机校招自动采集与更新管道")
    parser.add_argument("--seed-demo", action="store_true", help="写入内置演示数据（首次初始化推荐）")
    parser.add_argument("--clear-demo", action="store_true", help="清理内置演示数据，只保留真实抓取/精选岗位")
    parser.add_argument("--no-fetch", action="store_true", help="跳过外部数据源抓取")
    parser.add_argument("--no-llm", action="store_true", help="强制禁用 LLM，仅使用字典+规则清洗")
    parser.add_argument("--max-llm", type=int, default=20, help="单次运行最多调用 LLM 清洗的新增岗位数（默认 20）")
    parser.add_argument("--check-links", action="store_true", help="执行在招岗位链接活性巡检")
    parser.add_argument("--max-check-links", type=int, default=80, help="单次轮巡最多检查的链接数（默认 80）")
    parser.add_argument("--sync-supabase", action="store_true", help="同步数据到 Supabase（需配置环境变量）")
    parser.add_argument("--all", action="store_true", help="执行完整自动更新（抓取+清洗+导出）")
    args = parser.parse_args()

    run_pipeline(
        seed_demo=args.seed_demo,
        clear_demo=args.clear_demo,
        fetch_sources=not args.no_fetch,
        use_llm=not args.no_llm,
        max_llm_calls=args.max_llm,
        check_links=args.check_links,
        max_check_links=args.max_check_links,
        sync_supabase=args.sync_supabase,
    )


if __name__ == "__main__":
    main()
