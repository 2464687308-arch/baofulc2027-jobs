"""零依赖本地预览服务器（支持静态站点预览 + 本地 AI 公告解析与一键入库 API）。"""

from __future__ import annotations

import argparse
import functools
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict

from crawler.ai_enricher import AIEnricher
from crawler.config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODEL,
    MANUAL_JOBS_PATH,
    ROOT_DIR,
    SITE_DIR,
    SITE_URL,
)
from crawler.models import JobRecord
from crawler.storage import JobStorage

LOCAL_ADMIN_HTML = ROOT_DIR / "local_tools" / "admin.html"


class JobBoardHandler(SimpleHTTPRequestHandler):
    def _send_json(self, data: Dict[str, Any], status: int = 200) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(min(length, 262144)).decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}

    def do_GET(self) -> None:
        if self.path == "/admin.html" or self.path == "/admin":
            if LOCAL_ADMIN_HTML.exists():
                content = LOCAL_ADMIN_HTML.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
        if self.path == "/api/health":
            self._send_json({"ok": True, "service": "baofulc2027-jobs"})
            return
        if self.path == "/api/config/status":
            self._send_json(
                {
                    "site_url": SITE_URL,
                    "llm_base_url": LLM_BASE_URL,
                    "llm_model": LLM_MODEL,
                    "has_api_key": bool(LLM_API_KEY),
                }
            )
            return
        super().do_GET()

    def do_POST(self) -> None:
        if self.path == "/api/ai/parse":
            self._handle_ai_parse()
            return
        if self.path == "/api/ai/parse-batch":
            self._handle_ai_parse_batch()
            return
        if self.path == "/api/jobs/save":
            self._handle_job_save()
            return
        if self.path == "/api/jobs/save-batch":
            self._handle_jobs_save_batch()
            return
        self._send_json({"error": "Not found"}, status=404)

    def _handle_ai_parse_batch(self) -> None:
        try:
            body = self._read_json_body()
            raw_text = str(body.get("raw_text") or "").strip()
            source_url = str(body.get("source_url") or "").strip()
            source_name = str(body.get("source_name") or "公众号/小红书批量收录").strip()
            if not raw_text:
                self._send_json({"error": "请先粘贴公众号或小红书招聘合集原文"}, status=400)
                return

            base_url = str(body.get("base_url") or LLM_BASE_URL).strip()
            api_key = str(body.get("api_key") or LLM_API_KEY).strip()
            model = str(body.get("model") or LLM_MODEL).strip()
            enricher = AIEnricher(base_url=base_url, api_key=api_key, model=model)
            jobs = enricher.extract_multiple_jobs(raw_text, source_url=source_url, source_name=source_name)
            self._send_json(
                {
                    "ok": True,
                    "mode": "llm" if enricher.is_llm_enabled else "heuristic",
                    "count": len(jobs),
                    "jobs": [j.to_public_dict() for j in jobs],
                }
            )
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def _handle_jobs_save_batch(self) -> None:
        try:
            body = self._read_json_body()
            items = body.get("jobs") or []
            if not isinstance(items, list) or not items:
                self._send_json({"error": "没有可保存的岗位"}, status=400)
                return

            saved_records = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                company = str(it.get("company_name") or "").strip()
                title = str(it.get("title") or "").strip()
                source_url = str(it.get("source_url") or it.get("apply_url") or SITE_URL).strip()
                if not company or not title:
                    continue
                saved_records.append(
                    JobRecord(
                        company_name=company,
                        employer_type=str(it.get("employer_type") or "other"),
                        employer_tags=list(it.get("employer_tags") or []),
                        title=title,
                        batch=str(it.get("batch") or "2027春招"),
                        directions=list(it.get("directions") or []),
                        is_cs_eligible=True,
                        cs_eligible_note=str(it.get("cs_eligible_note") or "计算机及相关专业可投"),
                        locations=list(it.get("locations") or []),
                        apply_method=str(it.get("apply_method") or "online"),
                        apply_url=str(it.get("apply_url") or ""),
                        apply_email=str(it.get("apply_email") or ""),
                        email_subject_tpl=str(it.get("email_subject_tpl") or ""),
                        source_url=source_url,
                        apply_start_at=it.get("apply_start_at") or None,
                        deadline_at=it.get("deadline_at") or None,
                        deadline_type=str(it.get("deadline_type") or ("exact" if it.get("deadline_at") else "rolling")),
                        summary=str(it.get("summary") or ""),
                        source_name=str(it.get("source_name") or "公众号/小红书批量收录"),
                    ).finalize()
                )

            MANUAL_JOBS_PATH.parent.mkdir(parents=True, exist_ok=True)
            if MANUAL_JOBS_PATH.exists():
                manual_doc = json.loads(MANUAL_JOBS_PATH.read_text(encoding="utf-8"))
                jobs_list = manual_doc.get("jobs", []) if isinstance(manual_doc, dict) else manual_doc
            else:
                jobs_list = []

            new_keys = {r.dedup_key for r in saved_records}
            jobs_list = [j for j in jobs_list if j.get("dedup_key") not in new_keys]
            for r in reversed(saved_records):
                jobs_list.insert(0, r.to_public_dict())
            MANUAL_JOBS_PATH.write_text(
                json.dumps({"description": "站长精选/公众号与小红书AI收录岗位列表", "jobs": jobs_list}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            storage = JobStorage()
            storage.upsert_jobs(saved_records)
            payload = storage.export_static_site_data()
            self._send_json({"ok": True, "saved": len(saved_records), "total": payload["total"]})
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def _handle_ai_parse(self) -> None:
        try:
            body = self._read_json_body()
            raw_text = str(body.get("raw_text") or "").strip()
            source_url = str(body.get("source_url") or "").strip()
            if not raw_text:
                self._send_json({"error": "请先粘贴招聘公告原文"}, status=400)
                return

            base_url = str(body.get("base_url") or LLM_BASE_URL).strip()
            api_key = str(body.get("api_key") or LLM_API_KEY).strip()
            model = str(body.get("model") or LLM_MODEL).strip()
            use_llm = bool(body.get("use_llm", True)) and bool(api_key and model)

            enricher = AIEnricher(base_url=base_url, api_key=api_key, model=model)
            draft = JobRecord(
                company_name="",
                title="",
                source_url=source_url or SITE_URL,
                source_name="站长AI收录",
                raw_text=raw_text,
            )
            mode = "llm" if use_llm else "heuristic"
            warning = ""
            if use_llm:
                try:
                    extracted = enricher.call_llm(raw_text, source_url=source_url)
                    enricher._apply_llm_result(draft, extracted)
                    draft.finalize()
                except Exception as exc:
                    mode = "heuristic_fallback"
                    warning = f"LLM 调用失败，已自动降级为规则模式：{exc}"
                    enricher.heuristic_extract(draft)
            else:
                enricher.heuristic_extract(draft)

            self._send_json({"ok": True, "mode": mode, "warning": warning, "job": draft.to_public_dict()})
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def _handle_job_save(self) -> None:
        try:
            body = self._read_json_body()
            company_name = str(body.get("company_name") or "").strip()
            title = str(body.get("title") or "").strip()
            source_url = str(body.get("source_url") or body.get("apply_url") or "").strip()
            if not company_name or not title or not source_url:
                self._send_json({"error": "单位名称、岗位名称和原公告/投递链接为必填项"}, status=400)
                return

            job = JobRecord(
                company_name=company_name,
                employer_type=str(body.get("employer_type") or "other"),
                employer_tags=list(body.get("employer_tags") or []),
                title=title,
                batch=str(body.get("batch") or "2027春招"),
                directions=list(body.get("directions") or []),
                is_cs_eligible=bool(body.get("is_cs_eligible", True)),
                cs_eligible_note=str(body.get("cs_eligible_note") or "计算机及相关专业可投"),
                locations=list(body.get("locations") or []),
                apply_method=str(body.get("apply_method") or "online"),
                apply_url=str(body.get("apply_url") or ""),
                apply_email=str(body.get("apply_email") or ""),
                email_subject_tpl=str(body.get("email_subject_tpl") or ""),
                source_url=source_url,
                apply_start_at=body.get("apply_start_at") or None,
                deadline_at=body.get("deadline_at") or None,
                deadline_type=str(body.get("deadline_type") or ("exact" if body.get("deadline_at") else "rolling")),
                summary=str(body.get("summary") or ""),
                source_name=str(body.get("source_name") or "站长AI收录"),
            ).finalize()

            # 1. 追加/更新到 crawler/data/manual_jobs.json，便于 Git 持久化
            MANUAL_JOBS_PATH.parent.mkdir(parents=True, exist_ok=True)
            if MANUAL_JOBS_PATH.exists():
                manual_doc = json.loads(MANUAL_JOBS_PATH.read_text(encoding="utf-8"))
                jobs_list = manual_doc.get("jobs", []) if isinstance(manual_doc, dict) else manual_doc
            else:
                manual_doc = {"description": "站长精选/AI收录岗位列表", "jobs": []}
                jobs_list = manual_doc["jobs"]

            pub = job.to_public_dict()
            jobs_list = [j for j in jobs_list if j.get("dedup_key") != job.dedup_key]
            jobs_list.insert(0, pub)
            manual_doc = {"description": "站长精选/AI收录岗位列表", "jobs": jobs_list}
            MANUAL_JOBS_PATH.write_text(json.dumps(manual_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            # 2. 入库 SQLite 并即时刷新静态 JSON 与 RSS
            storage = JobStorage()
            storage.upsert_jobs([job])
            payload = storage.export_static_site_data()
            self._send_json({"ok": True, "job": pub, "total": payload["total"]})
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main() -> None:
    parser = argparse.ArgumentParser(description="启动本地预览与 AI 收录服务器")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（仅本地安全监听）")
    parser.add_argument("--port", type=int, default=8080, help="监听端口")
    args = parser.parse_args()

    handler = functools.partial(JobBoardHandler, directory=str(SITE_DIR))
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"本地预览已启动: http://{args.host}:{args.port}")
    print(f"本地 AI 公告收录台: http://{args.host}:{args.port}/admin.html")
    print(f"静态站点目录: {SITE_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
