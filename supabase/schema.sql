-- Supabase / PostgreSQL 建表脚本（可选云端数据库，与本地 SQLite 字段完全一致）

CREATE TABLE IF NOT EXISTS jobs (
  id                BIGSERIAL PRIMARY KEY,
  dedup_key         TEXT UNIQUE NOT NULL,

  -- 企业 / 单位性质
  company_name      TEXT NOT NULL,
  employer_type     TEXT NOT NULL CHECK (
    employer_type IN (
      'central_soe',        -- 央企
      'local_soe',          -- 国企
      'public_institution', -- 事业单位
      'private',            -- 私企/民企
      'foreign',            -- 外企
      'other'               -- 其他
    )
  ),
  employer_tags     JSONB DEFAULT '[]'::jsonb,

  -- 岗位与计算机专业匹配
  title             TEXT NOT NULL,
  batch             TEXT NOT NULL,
  directions        JSONB DEFAULT '[]'::jsonb,
  is_cs_eligible    BOOLEAN DEFAULT TRUE,
  cs_eligible_note  TEXT DEFAULT '',
  locations         JSONB DEFAULT '[]'::jsonb,

  -- 投递状态、链接与截止时间
  apply_status      TEXT NOT NULL CHECK (
    apply_status IN ('open', 'closing_soon', 'upcoming', 'closed', 'unknown')
  ),
  apply_method      TEXT NOT NULL CHECK (
    apply_method IN ('online', 'email', 'wechat', 'notice_only')
  ),
  apply_url         TEXT DEFAULT '',
  apply_email       TEXT DEFAULT '',
  email_subject_tpl TEXT DEFAULT '',
  source_url        TEXT NOT NULL,
  apply_start_at    TIMESTAMPTZ,
  deadline_at       TIMESTAMPTZ,
  deadline_type     TEXT NOT NULL CHECK (
    deadline_type IN ('exact', 'rolling', 'batch')
  ),

  -- 摘要、来源与自动巡检状态
  summary           TEXT DEFAULT '',
  source_name       TEXT NOT NULL,
  closed_reason     TEXT DEFAULT '',
  last_verified_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  published_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_jobs_employer_type ON jobs (employer_type);
CREATE INDEX IF NOT EXISTS idx_jobs_apply_status ON jobs (apply_status);
CREATE INDEX IF NOT EXISTS idx_jobs_deadline_at ON jobs (deadline_at);
CREATE INDEX IF NOT EXISTS idx_jobs_batch ON jobs (batch);

CREATE TABLE IF NOT EXISTS crawl_logs (
  id            BIGSERIAL PRIMARY KEY,
  source_name   TEXT NOT NULL,
  fetched_count INTEGER DEFAULT 0,
  upserted_count INTEGER DEFAULT 0,
  status        TEXT NOT NULL,
  error_message TEXT DEFAULT '',
  ran_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
