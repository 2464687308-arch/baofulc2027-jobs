"""SQLite 持久化存储 + 静态 JSON / RSS 2.0 / Sitemap.xml 导出 + 可选 Supabase 同步。"""

from __future__ import annotations

import json
import sqlite3
import urllib.request
from contextlib import contextmanager
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional
from xml.sax.saxutils import escape

from crawler.config import (
    DATA_DIR,
    DB_PATH,
    SITE_DATA_DIR,
    SITE_DIR,
    SITE_TITLE,
    SITE_URL,
    SUPABASE_SERVICE_KEY,
    SUPABASE_URL,
)
from crawler.employer_classifier import EMPLOYER_TYPE_LABELS
from crawler.models import JobRecord
from crawler.status_engine import compute_apply_status, is_phd_only, now_beijing, parse_beijing_dt

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  dedup_key         TEXT UNIQUE NOT NULL,
  company_name      TEXT NOT NULL,
  employer_type     TEXT NOT NULL,
  employer_tags     TEXT NOT NULL DEFAULT '[]',
  title             TEXT NOT NULL,
  batch             TEXT NOT NULL,
  directions        TEXT NOT NULL DEFAULT '[]',
  is_cs_eligible    INTEGER NOT NULL DEFAULT 1,
  cs_eligible_note  TEXT NOT NULL DEFAULT '',
  education         TEXT NOT NULL DEFAULT 'unknown',
  locations         TEXT NOT NULL DEFAULT '[]',
  apply_status      TEXT NOT NULL,
  apply_method      TEXT NOT NULL,
  apply_url         TEXT NOT NULL DEFAULT '',
  apply_email       TEXT NOT NULL DEFAULT '',
  email_subject_tpl TEXT NOT NULL DEFAULT '',
  source_url        TEXT NOT NULL,
  apply_start_at    TEXT,
  deadline_at       TEXT,
  deadline_type     TEXT NOT NULL,
  summary           TEXT NOT NULL DEFAULT '',
  source_name       TEXT NOT NULL,
  closed_reason     TEXT NOT NULL DEFAULT '',
  last_verified_at  TEXT NOT NULL,
  published_at      TEXT NOT NULL,
  created_at        TEXT NOT NULL,
  updated_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_employer_type ON jobs(employer_type);
CREATE INDEX IF NOT EXISTS idx_jobs_apply_status ON jobs(apply_status);
CREATE INDEX IF NOT EXISTS idx_jobs_deadline_at ON jobs(deadline_at);

CREATE TABLE IF NOT EXISTS crawl_logs (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  source_name    TEXT NOT NULL,
  fetched_count  INTEGER NOT NULL DEFAULT 0,
  upserted_count INTEGER NOT NULL DEFAULT 0,
  status         TEXT NOT NULL,
  error_message  TEXT NOT NULL DEFAULT '',
  ran_at         TEXT NOT NULL
);
"""


class JobStorage:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SQLITE_SCHEMA)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            if "education" not in cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN education TEXT NOT NULL DEFAULT 'unknown'")

    def count_jobs(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM jobs").fetchone()
            return int(row["cnt"]) if row else 0

    def existing_dedup_keys(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT dedup_key FROM jobs").fetchall()
            return {str(r["dedup_key"]) for r in rows}

    def delete_by_source(self, source_name: str) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE source_name = ?", (source_name,))
            return int(cur.rowcount or 0)

    def bootstrap_from_json(self, json_path: Optional[Path] = None) -> int:
        """在无状态环境（如 GitHub Actions）首次运行时，从已有 jobs.json 恢复历史记录。"""
        target = json_path or (SITE_DATA_DIR / "jobs.json")
        if self.count_jobs() > 0 or not target.exists():
            return 0
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
        except Exception:
            return 0
        raw_jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
        records: List[JobRecord] = []
        for item in raw_jobs:
            if not isinstance(item, dict) or not item.get("company_name") or not item.get("title"):
                continue
            records.append(
                JobRecord(
                    company_name=item["company_name"],
                    employer_type=item.get("employer_type", "other"),
                    employer_tags=list(item.get("employer_tags") or []),
                    title=item["title"],
                    batch=item.get("batch", "2027春招"),
                    directions=list(item.get("directions") or []),
                    is_cs_eligible=bool(item.get("is_cs_eligible", True)),
                    cs_eligible_note=item.get("cs_eligible_note", ""),
                    education=item.get("education", "unknown"),
                    locations=list(item.get("locations") or []),
                    apply_status=item.get("apply_status", "open"),
                    apply_method=item.get("apply_method", "online"),
                    apply_url=item.get("apply_url", ""),
                    apply_email=item.get("apply_email", ""),
                    email_subject_tpl=item.get("email_subject_tpl", ""),
                    source_url=item.get("source_url") or item.get("apply_url") or SITE_URL,
                    apply_start_at=item.get("apply_start_at"),
                    deadline_at=item.get("deadline_at"),
                    deadline_type=item.get("deadline_type", "exact"),
                    summary=item.get("summary", ""),
                    source_name=item.get("source_name", "历史归档"),
                    closed_reason=item.get("closed_reason", ""),
                    dedup_key=item.get("dedup_key", ""),
                    last_verified_at=item.get("last_verified_at", ""),
                    published_at=item.get("published_at", ""),
                )
            )
        return self.upsert_jobs(records)

    def upsert_jobs(self, jobs: List[JobRecord]) -> int:
        if not jobs:
            return 0
        now_iso = now_beijing().isoformat(timespec="seconds")
        count = 0
        with self._connect() as conn:
            for job in jobs:
                job.finalize()
                conn.execute(
                    """
                    INSERT INTO jobs (
                      dedup_key, company_name, employer_type, employer_tags,
                      title, batch, directions, is_cs_eligible, cs_eligible_note,
                      education, locations, apply_status, apply_method, apply_url, apply_email,
                      email_subject_tpl, source_url, apply_start_at, deadline_at,
                      deadline_type, summary, source_name, closed_reason,
                      last_verified_at, published_at, created_at, updated_at
                    ) VALUES (
                      ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    ON CONFLICT(dedup_key) DO UPDATE SET
                      company_name = excluded.company_name,
                      employer_type = excluded.employer_type,
                      employer_tags = excluded.employer_tags,
                      title = excluded.title,
                      batch = excluded.batch,
                      directions = excluded.directions,
                      is_cs_eligible = excluded.is_cs_eligible,
                      cs_eligible_note = excluded.cs_eligible_note,
                      education = excluded.education,
                      locations = excluded.locations,
                      apply_status = excluded.apply_status,
                      apply_method = excluded.apply_method,
                      apply_url = excluded.apply_url,
                      apply_email = excluded.apply_email,
                      email_subject_tpl = excluded.email_subject_tpl,
                      source_url = excluded.source_url,
                      apply_start_at = excluded.apply_start_at,
                      deadline_at = excluded.deadline_at,
                      deadline_type = excluded.deadline_type,
                      summary = excluded.summary,
                      source_name = excluded.source_name,
                      closed_reason = excluded.closed_reason,
                      last_verified_at = excluded.last_verified_at,
                      updated_at = excluded.updated_at
                    """,
                    (
                        job.dedup_key,
                        job.company_name,
                        job.employer_type,
                        json.dumps(job.employer_tags, ensure_ascii=False),
                        job.title,
                        job.batch,
                        json.dumps(job.directions, ensure_ascii=False),
                        1 if job.is_cs_eligible else 0,
                        job.cs_eligible_note,
                        job.education,
                        json.dumps(job.locations, ensure_ascii=False),
                        job.apply_status,
                        job.apply_method,
                        job.apply_url,
                        job.apply_email,
                        job.email_subject_tpl,
                        job.source_url,
                        job.apply_start_at,
                        job.deadline_at,
                        job.deadline_type,
                        job.summary,
                        job.source_name,
                        job.closed_reason,
                        job.last_verified_at,
                        job.published_at,
                        now_iso,
                        now_iso,
                    ),
                )
                count += 1
        return count

    def log_crawl(
        self,
        source_name: str,
        fetched_count: int,
        upserted_count: int,
        status: str = "ok",
        error_message: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO crawl_logs (source_name, fetched_count, upserted_count, status, error_message, ran_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    source_name,
                    fetched_count,
                    upserted_count,
                    status,
                    error_message,
                    now_beijing().isoformat(timespec="seconds"),
                ),
            )

    def refresh_all_statuses(self) -> int:
        """按当前北京时间重新计算全表实时投递状态。"""
        updated = 0
        now_dt = now_beijing()
        now_iso = now_dt.isoformat(timespec="seconds")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, apply_start_at, deadline_at, deadline_type, apply_status, closed_reason FROM jobs"
            ).fetchall()
            for row in rows:
                new_status, new_reason = compute_apply_status(
                    apply_start_at=row["apply_start_at"],
                    deadline_at=row["deadline_at"],
                    deadline_type=row["deadline_type"],
                    current_status=row["apply_status"],
                    closed_reason=row["closed_reason"],
                    now=now_dt,
                )
                if new_status != row["apply_status"] or (new_reason and new_reason != row["closed_reason"]):
                    conn.execute(
                        "UPDATE jobs SET apply_status = ?, closed_reason = ?, updated_at = ? WHERE id = ?",
                        (new_status, new_reason or row["closed_reason"], now_iso, row["id"]),
                    )
                    updated += 1
        return updated

    def mark_link_result(self, dedup_key: str, is_alive: bool, closed_reason: str = "") -> None:
        now_iso = now_beijing().isoformat(timespec="seconds")
        with self._connect() as conn:
            if is_alive:
                conn.execute(
                    "UPDATE jobs SET last_verified_at = ?, updated_at = ? WHERE dedup_key = ?",
                    (now_iso, now_iso, dedup_key),
                )
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET apply_status = 'closed', closed_reason = ?, last_verified_at = ?, updated_at = ?
                    WHERE dedup_key = ?
                    """,
                    (closed_reason or "链接巡检已失效", now_iso, now_iso, dedup_key),
                )

    def purge_phd_only_jobs(self) -> int:
        """清理数据库中仅限博士/博士后的岗位。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, cs_eligible_note, summary, education FROM jobs"
            ).fetchall()
            to_delete = [
                (r["id"],)
                for r in rows
                if is_phd_only(
                    title=r["title"] or "",
                    raw_text=f"{r['cs_eligible_note'] or ''} {r['summary'] or ''}",
                    education=r["education"] or "",
                )
            ]
            if to_delete:
                conn.executemany("DELETE FROM jobs WHERE id = ?", to_delete)
        return len(to_delete)

    def list_jobs(self, only_cs_eligible: bool = True, exclude_phd_only: bool = True) -> List[Dict[str, Any]]:
        clauses = []
        if only_cs_eligible:
            clauses.append("is_cs_eligible = 1")
        if exclude_phd_only:
            clauses.append("COALESCE(education, 'bachelor') != 'phd'")
        query = "SELECT * FROM jobs"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY published_at DESC, id DESC"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()

        result: List[Dict[str, Any]] = []
        for r in rows:
            result.append(
                {
                    "id": r["id"],
                    "dedup_key": r["dedup_key"],
                    "company_name": r["company_name"],
                    "employer_type": r["employer_type"],
                    "employer_type_label": EMPLOYER_TYPE_LABELS.get(r["employer_type"], "其他"),
                    "employer_tags": json.loads(r["employer_tags"] or "[]"),
                    "title": r["title"],
                    "batch": r["batch"],
                    "directions": json.loads(r["directions"] or "[]"),
                    "is_cs_eligible": bool(r["is_cs_eligible"]),
                    "cs_eligible_note": r["cs_eligible_note"],
                    "education": r["education"] or "unknown",
                    "locations": json.loads(r["locations"] or "[]"),
                    "apply_status": r["apply_status"],
                    "apply_method": r["apply_method"],
                    "apply_url": r["apply_url"],
                    "apply_email": r["apply_email"],
                    "email_subject_tpl": r["email_subject_tpl"],
                    "source_url": r["source_url"],
                    "apply_start_at": r["apply_start_at"],
                    "deadline_at": r["deadline_at"],
                    "deadline_type": r["deadline_type"],
                    "summary": r["summary"],
                    "source_name": r["source_name"],
                    "closed_reason": r["closed_reason"],
                    "last_verified_at": r["last_verified_at"],
                    "published_at": r["published_at"],
                }
            )
        return result

    def export_static_site_data(
        self,
        site_dir: Path = SITE_DIR,
        site_url: str = SITE_URL,
        site_title: str = SITE_TITLE,
    ) -> Dict[str, Any]:
        """导出静态前端所需的 jobs.json、rss.xml 和 sitemap.xml。"""
        self.purge_phd_only_jobs()
        self.refresh_all_statuses()
        jobs = self.list_jobs(only_cs_eligible=True, exclude_phd_only=True)
        generated_at = now_beijing().isoformat(timespec="seconds")

        data_dir = site_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        payload = {
            "site_url": site_url,
            "site_title": site_title,
            "generated_at": generated_at,
            "total": len(jobs),
            "jobs": jobs,
        }
        (data_dir / "jobs.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        self._write_rss(site_dir / "rss.xml", jobs, site_url, site_title)
        self._write_sitemap(site_dir / "sitemap.xml", site_url, generated_at)
        return payload

    def _write_rss(
        self, path: Path, jobs: List[Dict[str, Any]], site_url: str, site_title: str
    ) -> None:
        now_rfc = format_datetime(now_beijing())
        items_xml: List[str] = []
        active_jobs = [j for j in jobs if j["apply_status"] in ("open", "closing_soon", "upcoming")]
        for job in active_jobs[:50]:
            pub_dt = parse_beijing_dt(job["published_at"]) or now_beijing()
            deadline_txt = job["deadline_at"] or ("招满即止" if job["deadline_type"] == "rolling" else "详见官网")
            link = job["apply_url"] or job["source_url"] or site_url
            desc = (
                f"[{job['employer_type_label']}] {job['company_name']} - {job['title']}\n"
                f"批次：{job['batch']} | 状态：{job['apply_status']} | 截止：{deadline_txt}\n"
                f"专业要求：{job['cs_eligible_note']}\n"
                f"要点：{job['summary']}"
            )
            items_xml.append(
                "\n".join(
                    [
                        "    <item>",
                        f"      <title>{escape('[' + job['employer_type_label'] + '] ' + job['company_name'] + ' - ' + job['title'])}</title>",
                        f"      <link>{escape(link)}</link>",
                        f"      <guid isPermaLink=\"false\">{escape(job['dedup_key'])}</guid>",
                        f"      <pubDate>{format_datetime(pub_dt)}</pubDate>",
                        f"      <description>{escape(desc)}</description>",
                        "    </item>",
                    ]
                )
            )

        rss_xml = "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<rss version="2.0">',
                "  <channel>",
                f"    <title>{escape(site_title)}</title>",
                f"    <link>{escape(site_url)}</link>",
                "    <description>计算机专业及可投递校园招聘自动更新聚合（央企/国企/事业单位/私企/外企）</description>",
                "    <language>zh-CN</language>",
                f"    <lastBuildDate>{now_rfc}</lastBuildDate>",
                *items_xml,
                "  </channel>",
                "</rss>",
                "",
            ]
        )
        path.write_text(rss_xml, encoding="utf-8")

    def _write_sitemap(self, path: Path, site_url: str, generated_at: str) -> None:
        xml = "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
                "  <url>",
                f"    <loc>{escape(site_url)}/</loc>",
                f"    <lastmod>{generated_at}</lastmod>",
                "    <changefreq>hourly</changefreq>",
                "    <priority>1.0</priority>",
                "  </url>",
                "  <url>",
                f"    <loc>{escape(site_url)}/rss.xml</loc>",
                f"    <lastmod>{generated_at}</lastmod>",
                "    <changefreq>hourly</changefreq>",
                "    <priority>0.6</priority>",
                "  </url>",
                "</urlset>",
                "",
            ]
        )
        path.write_text(xml, encoding="utf-8")

    def sync_to_supabase(self) -> int:
        """可选：将本地 SQLite 岗位批量 Upsert 到 Supabase REST API（零 SDK 依赖）。"""
        if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
            return 0
        jobs = self.list_jobs(only_cs_eligible=False)
        if not jobs:
            return 0
        rows = []
        for j in jobs:
            row = dict(j)
            row.pop("id", None)
            row.pop("employer_type_label", None)
            rows.append(row)

        req = urllib.request.Request(
            f"{SUPABASE_URL}/rest/v1/jobs?on_conflict=dedup_key",
            data=json.dumps(rows, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "apikey": SUPABASE_SERVICE_KEY,
                "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
                "Prefer": "resolution=merge-duplicates",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status not in (200, 201, 204):
                raise RuntimeError(f"Supabase 同步失败: HTTP {resp.status}")
        return len(rows)
