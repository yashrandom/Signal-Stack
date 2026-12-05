# Signal Stack — technical documentation

## 1. Architecture and data flow

The app runs a FastAPI server with a plain JavaScript dashboard. SQLite stores companies, structured profiles, interview answers, source candidates, signal observations, crawl attempts, reports, tracked actions, audits, profile revisions, scheduled due times and job logs. `app/schema.sql` is the complete schema; foreign keys and WAL are enabled. There are no hidden remote services or frontend-only placeholder screens.

Company URL → bounded public research → source-labelled company observations → adaptive interview → candidate discovery → human source approval → fetch/extraction → deduplication → interpretation/ranking → immutable brief → action tracking. SQLite state remains across restarts. Upload bytes stay under `data/uploads`.

The default installation is local and single-user. Bind to 127.0.0.1. Use one Uvicorn worker because scheduler ownership and per-company locks are process-local. This avoids distributed coordination complexity for the screening assignment.

## 2. Company understanding, interview and source discovery

Website text is supplied to a local Ollama model through JSON-schema-constrained chat responses. Company-reported statements, extracted business context and uncertain assumptions are separated. With no model, sector/keyword inference is explicitly labelled rules mode. Founder edits are authoritative business context, not proof of public claims.

Ten main interview slots cover business-specific revenue, segments, problems, differentiation, alternatives, market exposure, material changes, priorities, internal data and decisions. Each next question uses company context and preceding answers; already asked questions are persisted. Confidential skips save no answer or follow-up. Optional follow-ups do not consume the ten slots. Saved answers can be edited; future cached unanswered questions are invalidated.

Ollama proposes queries, not unverifiable URLs. Free search results produce candidate customer communities, alternative providers and market/regulatory sources with query provenance and a reason. The fallback generates different queries from business context and broad sector vocabularies; **there are no per-company competitor arrays or pre-written intelligence events**. Candidate competitors are deduplicated by domain, comparison publishers are filtered, and users confirm actual overlap. Linked feeds/update pages are also proposed after collection. Candidates remain pending until review.

## 3. Crawling, evidence and reliability

Collection checks URL syntax, public DNS addresses, standard ports, robots rules and each redirect. Timeouts, maximum response bytes, per-host pacing and robots crawl delays bound work. Non-200 responses, inaccessible robots and protection pages create visible failures. Public HTML and RSS/Atom are supported; authentication, paywall/CAPTCHA bypass and JavaScript browser rendering are not implemented. Explicit source approval includes access-terms review.

Each signal records its direct URL, publication date when present, discovery timestamp, original evidence snippet, content hash, capture type, source ID and event type. Same content and syndicated headlines are deduplicated without treating copies as corroboration. URL changes preserve older observations. Unknown publication dates remain unknown; current brief inclusion depends on publication recency or explicit changed/internal observations. Old and undated pages appear only as baseline watch context.

CSV and XLSX files become row-located internal observations; PDFs become page-located observations; text becomes paragraph-located observations. Imports are bounded to 10 MB, 1,000 records or 100 PDF pages. Scanned PDFs require OCR outside this application. Duplicate file content is not reimported under a different name. Internal statements are always labelled internally reported.

## 4. Analysis, ranking and reports

The model receives untrusted evidence as data, never tool instructions. It can propose a summary, business implication, affected area, opportunity/threat/neutral assessment, urgency, impact, strategic relevance, next step and suggested owner. It cannot set verification status, evidence links, evidence quotes or publication dates. Structured validation rejects invalid fields; failures fall back transparently.

Ranking is `0.30×relevance + 0.25×impact + 0.15×urgency + 0.15×reliability + 0.10×recency + 0.05×novelty`, each factor 0–100. Publication recency decays as `100×exp(-age_days/30)`; unknown dates receive a low recency value. The full factor breakdown is exposed. Source reliability, evidence strength and strategic relevance remain distinct; no model confidence is presented as event truth.

The report renderer selects recent relevant evidence, includes the ten required sections and links every used signal in an appendix. Reports remain immutable. Three opportunities and five executive items are targets, not fabricated quotas. Empty categories and unmet targets are explicit. Actions are linked to their originating brief and signal. Markdown, sanitised printable HTML and email-draft exports are available.

Changing company context rescales source relevance and stored signal relevance, logs a before/after profile revision, marks old interpretations stale and launches new candidate discovery. Report generation reanalyses stale signals using retained excerpts, with that limitation recorded. Already issued reports retain their original interpretation.

## 5. Scheduling, operation and validation

APScheduler 3 dispatches four independent SQLite due times per company: weekly brief, monthly health audit, periodic source checks and discovery refresh. Cron triggers use IANA zones; the monthly date is restricted to 1–28. Due times survive restart, overdue schedules coalesce into one run, and interrupted runs are marked failed. A per-company lock prevents simultaneous pipeline work within one process. Each scheduled or manual pipeline has a visible result. Partial crawl failures remain visible even when a brief is generated.

The monthly audit checks approved source availability, inactivity, duplicate observations and declining relevance. It proposes additions and removals; it never silently changes approvals. Local execution stops when the host sleeps or the application closes.

Tests use isolated temporary databases and synthetic fixtures strictly outside the public demo. The validation inventory and observed source failures are under `demo/VALIDATION.md`. Live AI inference requires a locally running Ollama model and was not exercised in the build environment. Browser assets have no third-party CDN requirements. Public shared hosting additionally requires authentication and network-level egress protections.

Implementation references: [FastAPI file uploads](https://fastapi.tiangolo.com/tutorial/request-files/), [APScheduler 3 user guide](https://apscheduler.readthedocs.io/en/3.x/userguide.html), [Ollama structured outputs](https://ollama.com/blog/structured-outputs).
