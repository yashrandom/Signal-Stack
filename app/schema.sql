PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS companies (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, website TEXT NOT NULL,
 profile TEXT NOT NULL DEFAULT '{}', settings TEXT NOT NULL DEFAULT '{}',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS answers (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 slot INTEGER NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '',
 skipped INTEGER NOT NULL DEFAULT 0, followup TEXT NOT NULL DEFAULT '',
 followup_answer TEXT NOT NULL DEFAULT '', engine TEXT NOT NULL,
 updated_at TEXT NOT NULL, UNIQUE(company_id, slot)
);
CREATE TABLE IF NOT EXISTS sources (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 name TEXT NOT NULL, url TEXT NOT NULL, category TEXT NOT NULL,
 reason TEXT NOT NULL, competitor TEXT NOT NULL DEFAULT '',
 reliability INTEGER NOT NULL DEFAULT 50, status TEXT NOT NULL DEFAULT 'pending',
 terms_reviewed INTEGER NOT NULL DEFAULT 0, discovered_via TEXT NOT NULL DEFAULT '',
 health TEXT NOT NULL DEFAULT 'unchecked', last_checked TEXT, last_new TEXT,
 last_hash TEXT, last_error TEXT, duplicates INTEGER NOT NULL DEFAULT 0,
 relevance INTEGER NOT NULL DEFAULT 50, created_at TEXT NOT NULL,
 UNIQUE(company_id, url)
);
CREATE TABLE IF NOT EXISTS signals (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 source_id INTEGER NOT NULL REFERENCES sources(id), category TEXT NOT NULL,
 title TEXT NOT NULL, url TEXT NOT NULL, published_at TEXT, discovered_at TEXT NOT NULL,
 snippet TEXT NOT NULL, content_hash TEXT NOT NULL, event_type TEXT NOT NULL,
 verification TEXT NOT NULL, analysis TEXT NOT NULL, score REAL NOT NULL,
 reviewer_note TEXT NOT NULL DEFAULT '', duplicate_count INTEGER NOT NULL DEFAULT 0,
 UNIQUE(company_id, url, content_hash)
);
CREATE INDEX IF NOT EXISTS signal_company_date ON signals(company_id, discovered_at);
CREATE UNIQUE INDEX IF NOT EXISTS signal_company_hash ON signals(company_id, content_hash);
CREATE TABLE IF NOT EXISTS crawls (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 source_id INTEGER NOT NULL REFERENCES sources(id), started_at TEXT NOT NULL,
 status TEXT NOT NULL, new_records INTEGER NOT NULL DEFAULT 0,
 duplicates INTEGER NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS briefs (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 created_at TEXT NOT NULL, period_start TEXT NOT NULL, markdown TEXT NOT NULL,
 signal_ids TEXT NOT NULL, mode TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS actions (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 brief_id INTEGER NOT NULL REFERENCES briefs(id), signal_id INTEGER REFERENCES signals(id),
 title TEXT NOT NULL, owner TEXT NOT NULL, priority TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'todo', UNIQUE(brief_id, signal_id)
);
CREATE TABLE IF NOT EXISTS audits (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 created_at TEXT NOT NULL, report TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 kind TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
 status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS schedules (
 company_id INTEGER NOT NULL REFERENCES companies(id), kind TEXT NOT NULL,
 next_run TEXT NOT NULL, PRIMARY KEY(company_id, kind)
);
CREATE TABLE IF NOT EXISTS profile_changes (
 id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
 created_at TEXT NOT NULL, before_profile TEXT NOT NULL, after_profile TEXT NOT NULL,
 explanation TEXT NOT NULL
);
