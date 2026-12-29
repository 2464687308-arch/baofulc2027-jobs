"""核心模块自动化单元测试（纯标准库 unittest）。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawler.ai_enricher import AIEnricher
from crawler.employer_classifier import EmployerClassifier
from crawler.models import JobRecord, build_dedup_key
from crawler.sources.beisen_zhiye import _normalize_city
from crawler.sources.markdown_table import parse_markdown_tables
from crawler.sources.seed_demo import fetch_demo_jobs
from crawler.status_engine import BEIJING_TZ, compute_apply_status, infer_batch, infer_education
from crawler.storage import JobStorage


class TestStatusEngine(unittest.TestCase):
    def test_status_transitions(self) -> None:
        now = datetime(2026, 12, 28, 12, 0, 0, tzinfo=BEIJING_TZ)

        status, _ = compute_apply_status(
            apply_start_at="2027-01-02T09:00:00+08:00",
            deadline_at="2027-01-30T18:00:00+08:00",
            now=now,
        )
        self.assertEqual(status, "upcoming")

        status, _ = compute_apply_status(
            apply_start_at=None,
            deadline_at="2027-01-01T18:00:00+08:00",
            now=now,
        )
        self.assertEqual(status, "closing_soon")

        status, _ = compute_apply_status(
            apply_start_at=None,
            deadline_at="2027-02-15T18:00:00+08:00",
            now=now,
        )
        self.assertEqual(status, "open")

        status, reason = compute_apply_status(
            apply_start_at=None,
            deadline_at="2026-12-20T18:00:00+08:00",
            now=now,
        )
        self.assertEqual(status, "closed")
        self.assertIn("截止", reason)

        status, _ = compute_apply_status(
            apply_start_at=None,
            deadline_at=None,
            deadline_type="rolling",
            now=now,
        )
        self.assertEqual(status, "open")

    def test_infer_batch_accuracy(self) -> None:
        self.assertEqual(
            infer_batch(
                title="隧道交通安全 AI 算法岗(J33842)",
                published_at="2026-09-20T17:45:54+08:00",
                deadline_at="2026-12-31T00:00:00+08:00",
                fallback_batch="2027校招",
            ),
            "2027秋招",
        )
        self.assertEqual(
            infer_batch(
                title="2027届春招软件开发工程师",
                published_at="2026-12-25T10:00:00+08:00",
                fallback_batch="2027校招",
            ),
            "2027春招",
        )
        self.assertEqual(
            infer_batch(
                title="后端研发工程师",
                published_at="2027-02-20T10:00:00+08:00",
                fallback_batch="2027校招",
            ),
            "2027春招",
        )
        self.assertEqual(
            infer_batch(
                title="2027届春招提前批算法工程师",
                published_at="2026-12-28T10:00:00+08:00",
                fallback_batch="2027校招",
            ),
            "2027春招提前批",
        )
        self.assertEqual(
            infer_batch(
                title="视觉工程研发（27届博士提前批）",
                published_at="2026-12-28T10:00:00+08:00",
                fallback_batch="2027校招",
            ),
            "2027提前批",
        )
        self.assertEqual(
            infer_batch(
                title="大模型算法实习生",
                published_at="2026-12-25T10:00:00+08:00",
                fallback_batch="2027校招",
            ),
            "2027/28实习",
        )

    def test_infer_education(self) -> None:
        self.assertEqual(infer_education(raw_text="本科及以上学历，硕士优先"), "bachelor")
        self.assertEqual(infer_education(raw_text="全日制硕士研究生及以上学历"), "master")
        self.assertEqual(infer_education(title="软件研发工程师（博士）"), "phd")
        self.assertEqual(infer_education(title="广东省清远市事业单位2026年公开招聘博士研究生公告"), "phd")
        self.assertEqual(infer_education(title="博士后（前沿人工智能技术方向）", degree_hint="研究生"), "phd")
        self.assertEqual(infer_education(title="视觉工程研发（27届博士提前批）", degree_hint="研究生"), "phd")
        self.assertEqual(infer_education(title="人工智能科研岗", raw_text="1. 博士学历，计算机相关专业", degree_hint="研究生"), "phd")
        self.assertEqual(infer_education(title="27届校招-人工智能工程师", raw_text="计算机相关专业，博士优先"), "bachelor")
        self.assertEqual(infer_education(title="2026年博士、博士后、硕士岗位招聘公告"), "master")
        self.assertEqual(infer_education(title="开发工程师"), "bachelor")


class TestEmployerClassifier(unittest.TestCase):
    def setUp(self) -> None:
        self.clf = EmployerClassifier()

    def test_dictionary_and_heuristic_classification(self) -> None:
        canonical, emp_type, _ = self.clf.classify("农行研发中心")
        self.assertEqual(canonical, "中国农业银行")
        self.assertEqual(emp_type, "central_soe")

        _, emp_type, _ = self.clf.classify("中科院计算所")
        self.assertEqual(emp_type, "public_institution")

        _, emp_type, _ = self.clf.classify("上海数据集团")
        self.assertEqual(emp_type, "local_soe")

        _, emp_type, _ = self.clf.classify("ByteDance")
        self.assertEqual(emp_type, "private")

        _, emp_type, _ = self.clf.classify("Microsoft")
        self.assertEqual(emp_type, "foreign")

        _, emp_type, _ = self.clf.classify("某市大数据中心", raw_text="本次招聘纳入事业编制管理")
        self.assertEqual(emp_type, "public_institution")


class TestAIEnricher(unittest.TestCase):
    def test_heuristic_extraction(self) -> None:
        enricher = AIEnricher(api_key="", model="")
        job = JobRecord(
            company_name="某省信息中心",
            title="2027届网络安全工程师招聘",
            source_url="https://example.gov.cn/job1",
            source_name="测试源",
            raw_text="省属事业单位公开招聘计算机与网络安全专业，截止时间：2027年3月25日 17:00，投递至 hr@example.gov.cn",
        )
        enriched = enricher.enrich_job(job, use_llm=False)
        self.assertEqual(enriched.employer_type, "public_institution")
        self.assertTrue(enriched.is_cs_eligible)
        self.assertEqual(enriched.apply_email, "hr@example.gov.cn")
        self.assertEqual(enriched.apply_method, "email")
        self.assertIn("安全", enriched.directions)
        self.assertEqual(enriched.deadline_type, "exact")

    def test_heuristic_raw_paste_extraction(self) -> None:
        enricher = AIEnricher(api_key="", model="")
        sample = (
            "【2027届校园招聘】某省大数据发展管理局直属省大数据中心公开招聘公告\n"
            "单位性质：省属公益一类事业单位，纳入事业编制管理。\n"
            "专业要求：计算机科学与技术、软件工程、网络空间安全。\n"
            "工作地点：南京市。\n"
            "报名方式：请于2027年3月25日17:00前将个人简历发送至 campus@jsdata-center.gov.cn，"
            "邮件主题请注明“2027校招-岗位-姓名-学校”。"
        )
        job = JobRecord(
            company_name="",
            title="",
            source_url="https://example.gov.cn/notice/2027-cs",
            source_name="站长AI收录",
            raw_text=sample,
        )
        enriched = enricher.enrich_job(job, use_llm=False)
        self.assertEqual(enriched.employer_type, "public_institution")
        self.assertIn("大数据中心", enriched.company_name)
        self.assertIn("2027", enriched.title)
        self.assertEqual(enriched.locations, ["南京"])
        self.assertEqual(enriched.apply_email, "campus@jsdata-center.gov.cn")
        self.assertEqual(enriched.email_subject_tpl, "2027校招-岗位-姓名-学校")
        self.assertEqual(enriched.deadline_at, "2027-03-25T17:00:00+08:00")
        self.assertTrue(bool(enriched.summary))

    def test_llm_structured_enrichment_mocked(self) -> None:
        enricher = AIEnricher(
            base_url="https://newapi.dragon3api.com/v1",
            api_key="test-key",
            model="test-model",
        )
        fake_llm_output = {
            "company_name": "中国电信研究院",
            "employer_type": "central_soe",
            "employer_tags": ["央企", "云计算"],
            "title": "2027届分布式系统研发工程师",
            "batch": "2027春招",
            "directions": ["后端", "运维/云"],
            "is_cs_eligible": True,
            "cs_eligible_note": "计算机科学与技术、软件工程硕士优先",
            "locations": ["北京", "广州"],
            "apply_method": "online",
            "apply_url": "https://career.chinatelecom.example/apply",
            "apply_email": "",
            "email_subject_tpl": "",
            "apply_start_at": None,
            "deadline_at": "2027-04-30T18:00:00+08:00",
            "deadline_type": "exact",
            "summary": "央企核心研究院直招，聚焦云原生与算力调度。",
        }
        job = JobRecord(
            company_name="电信研究院",
            title="校招",
            source_url="https://career.chinatelecom.example/notice",
            source_name="测试源",
            raw_text="中国电信研究院2027届校园招聘公告...",
        )
        with patch.object(AIEnricher, "call_llm", return_value=fake_llm_output):
            enriched = enricher.enrich_job(job, use_llm=True)
        self.assertEqual(enriched.employer_type, "central_soe")
        self.assertEqual(enriched.apply_url, "https://career.chinatelecom.example/apply")
        self.assertEqual(enriched.locations, ["北京", "广州"])
        self.assertTrue(enriched.is_cs_eligible)


class TestStorageAndExport(unittest.TestCase):
    def test_upsert_dedup_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            storage = JobStorage(db_path=tmp_path / "test.db")
            demo_jobs = fetch_demo_jobs()

            first_count = storage.upsert_jobs(demo_jobs)
            second_count = storage.upsert_jobs(demo_jobs)
            self.assertEqual(first_count, len(demo_jobs))
            self.assertEqual(second_count, len(demo_jobs))

            listed = storage.list_jobs()
            self.assertEqual(len(listed), len(demo_jobs))

            site_dir = tmp_path / "site"
            payload = storage.export_static_site_data(
                site_dir=site_dir,
                site_url="https://zhaopin.baofulc2027.top",
                site_title="2027届计算机校招聚合看板",
            )
            self.assertEqual(payload["total"], len(demo_jobs))
            self.assertTrue((site_dir / "data" / "jobs.json").exists())
            self.assertTrue((site_dir / "rss.xml").exists())
            self.assertTrue((site_dir / "sitemap.xml").exists())

            rss_content = (site_dir / "rss.xml").read_text(encoding="utf-8")
            self.assertIn("https://zhaopin.baofulc2027.top", rss_content)
            self.assertIn("<rss version=\"2.0\">", rss_content)

            exported_json = json.loads((site_dir / "data" / "jobs.json").read_text(encoding="utf-8"))
            self.assertEqual(exported_json["site_url"], "https://zhaopin.baofulc2027.top")

            # 验证无状态 GitHub Actions 运行时可从已有 jobs.json 无损恢复
            fresh_storage = JobStorage(db_path=tmp_path / "fresh.db")
            restored = fresh_storage.bootstrap_from_json(site_dir / "data" / "jobs.json")
            self.assertEqual(restored, len(demo_jobs))
            self.assertEqual(fresh_storage.count_jobs(), len(demo_jobs))

    def test_dedup_key_stability(self) -> None:
        k1 = build_dedup_key("字节跳动", "2027春招", "研发/算法校招")
        k2 = build_dedup_key("字节跳动 ", "2027春招", "研发-算法校招")
        self.assertEqual(k1, k2)


class TestMarkdownTableAdapter(unittest.TestCase):
    def test_parse_chinese_campus_table(self) -> None:
        md = """
# 2027 计算机春招汇总

| 公司名称 | 单位性质 | 招聘岗位 | 工作城市 | 截止时间 | 投递链接 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **中国电信研究院** | 央企 | 后端/大模型算法 | 北京/广州 | 2027-04-15 | [官网投递](https://career.chinatelecom.example/apply) |
| **中科院软件所** | 事业单位 | 系统软件研发 | 北京 | 2027-03-31 18:00 | [查看公告](https://iscas.example.cn/2027) |
| ↳ | 事业单位 | 安全研发工程师 | 北京 | — | [查看公告](https://iscas.example.cn/2027-sec) |
"""
        jobs = parse_markdown_tables(md, source_name="开源汇总测试", default_batch="2027春招")
        self.assertEqual(len(jobs), 3)
        self.assertEqual(jobs[0].company_name, "中国电信研究院")
        self.assertEqual(jobs[0].apply_url, "https://career.chinatelecom.example/apply")
        self.assertEqual(jobs[0].locations, ["北京", "广州"])
        self.assertEqual(jobs[0].deadline_at, "2027-04-15T23:59:59+08:00")
        self.assertEqual(jobs[1].company_name, "中科院软件所")
        self.assertEqual(jobs[1].deadline_at, "2027-03-31T18:00:00+08:00")
        self.assertEqual(jobs[2].company_name, "中科院软件所")
        self.assertIsNone(jobs[2].deadline_at)

    def test_beisen_city_normalization(self) -> None:
        self.assertEqual(_normalize_city("湖北省·武汉市"), "武汉")
        self.assertEqual(_normalize_city("四川省·成都市·高新区"), "成都")
        self.assertEqual(_normalize_city("上海市·浦东新区"), "上海")
        self.assertEqual(_normalize_city("北京市"), "北京")

    def test_html_anchor_in_markdown_table(self) -> None:
        md = """
| Company | Role | Location | Application |
| --- | --- | --- | --- |
| <a href="https://www.apple.com"><strong>Apple</strong></a> | Software Engineer Intern - Core OS | Shanghai, China | <a href="https://jobs.apple.com/123">Apply</a> |
"""
        jobs = parse_markdown_tables(
            md,
            source_name="外企SWE",
            default_employer_type="foreign",
            include_keywords=["shanghai", "china"],
        )
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].company_name, "Apple")
        self.assertEqual(jobs[0].apply_url, "https://jobs.apple.com/123")
        self.assertIn("Shanghai", jobs[0].locations)

    def test_ccb_job_parser(self) -> None:
        from crawler.sources.ccb_job import _normalize_ccb_cities, parse_ccb_item

        self.assertEqual(_normalize_ccb_cities("上海市浦东新区"), ["上海"])
        self.assertEqual(_normalize_ccb_cities("广东省深圳市、广州市"), ["深圳", "广州"])
        sample = {
            "planId": "202703100001",
            "planPost": "20260202110631722305",
            "planPostName": "科技类专项人才",
            "planType": "XY",
            "orgId": "8ba3bc9962e2c55501636c1220b10648",
            "orgName": "建信金融科技有限责任公司",
            "secondOrgId": "8ba3bc9962e2c55501636c1220b10648",
            "secondOName": "建信金融科技有限责任公司",
            "workPlace": "上海市浦东新区",
            "postDate": "2027-03-10 09:00:00",
            "endDate": "2027-03-31",
            "planStatus": "1",
        }
        rec = parse_ccb_item(sample, {"name": "建信金融科技官方直连", "only_tech": False})
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(rec.company_name, "建信金融科技")
        self.assertEqual(rec.employer_type, "central_soe")
        self.assertEqual(rec.batch, "2027春招")
        self.assertEqual(rec.locations, ["上海"])
        self.assertEqual(rec.deadline_at, "2027-03-31T23:59:59+08:00")
        self.assertEqual(rec.apply_status, "open")
        self.assertIn("https://job1.ccb.com/cn/job/job_detail.html?", rec.apply_url)

    def test_plan_updater_dedup_and_deadline_extract(self) -> None:
        from crawler.plan_updater import _extract_deadline_from_text, _is_duplicate_of_existing

        dl, hint = _extract_deadline_from_text("本次报名截止时间为2027年1月4日（周一）17：00，请及时提交。")
        self.assertEqual(dl, "2027-01-04T17:00:00+08:00")
        self.assertIn("2027-01-04", hint)

        curated = [
            {"name": "成方金信（央行所属）", "link": "https://www.zhipin.com/dz/cfjx2027/", "is_forecast": False},
            {"name": "广州黄埔装备产业岗", "link": "https://www.hp.gov.cn/xwzx/tzgg/zpgg/content/post_11161870.html", "is_forecast": False},
            {"name": "平安银行春招", "link": "https://campus.pingan.com/pab", "is_forecast": True},
        ]
        # 别名去重（成方金融信息 == 成方金信）
        self.assertTrue(_is_duplicate_of_existing({"name": "成方金融信息技术服务有限公司", "link": "https://www.pbc.gov.cn/x", "is_forecast": False}, curated))
        # http vs https 同 URL 去重
        self.assertTrue(_is_duplicate_of_existing({"name": "黄埔区招聘", "link": "http://www.hp.gov.cn/xwzx/tzgg/zpgg/content/post_11161870.html", "is_forecast": False}, curated))
        # 预测项不阻挡今年真实发现
        self.assertFalse(_is_duplicate_of_existing({"name": "平安银行", "link": "https://example.com/pab-2027", "is_forecast": False}, curated))


if __name__ == "__main__":
    unittest.main()
