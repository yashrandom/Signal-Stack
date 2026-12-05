# Signal Stack

A working, locally runnable company-intelligence application for the EDXSO AI Engineer Intern assignment. Enter a company and website, complete a ten-question adaptive interview, discover and approve public sources, collect evidence, and create a Monday Morning Brief.

**Stack:** Python · FastAPI · SQLite · APScheduler 3 · local Ollama · plain JavaScript/CSS. No paid API, subscription, cloud AI fallback or frontend build step.

## Start on Windows

1. Extract this project ZIP.
2. Install Python **3.12** if needed. Open a terminal in the extracted `signal-stack` folder.
3. Double-click `start_windows.bat`, or run it from the terminal.
4. Open **http://127.0.0.1:8000**. Keep the terminal open.

For macOS/Linux, run `sh start.sh`.

Manual setup:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On macOS/Linux replace `.venv\Scripts\python` with `.venv/bin/python` and use `python3 -m venv .venv`.

## Enable free local AI

Install [Ollama](https://ollama.com/download), then run:

```text
ollama pull qwen2.5:3b
ollama serve
```

If the Ollama desktop app is already serving, the second command is unnecessary. Restart Signal Stack after changing `.env`. The sidebar changes to **Local AI connected** when the configured model is available. A 3B model is a reasonable starting point for an 8 GB machine; memory and speed depend on model quantisation and other applications. Choose a larger local model if your hardware permits.

`AI_MODE=auto` uses Ollama when available. With Ollama unavailable, a transparent, company-specific rules fallback keeps collection, interview flow and reporting usable. Every question and interpretation records its engine. **The bundled evidence run used the rules fallback; a live Ollama run was not validated in the build environment. Do not claim the snapshot is an AI-validated final submission.** Local AI is required for the intended AI demonstration.

## First complete workflow

1. **Company setup:** enter `MeetUniversity` and `https://www.meetuniversity.com`.
2. **Company profile:** inspect fetched website statements and assumptions. Confirm or correct industry, business description, keywords and priorities.
3. **Founder interview:** answer one question at a time. There are exactly ten main questions and optional follow-ups. Skip confidential questions; revisit saved answers whenever needed.
4. **Signal stack:** discover source candidates. Inspect each source, business overlap, cadence and access terms; approve only useful sources. Competitor candidates are discovered from searches, never from a hard-coded company list.
5. **Check sources:** the crawler checks robots.txt, public accessibility and redirects, then extracts RSS/Atom or HTML records. Follow-on links are proposed for separate review.
6. **Internal intelligence:** upload authorised CSV, XLSX, PDF or text files. Source locators identify original rows/pages. No private company dataset is included.
7. **Intelligence feed:** filter by category, competitor, discovery dates, relevance, impact and review status. Open the evidence panel to inspect publication/discovery dates and the ranking breakdown.
8. **Monday brief:** check sources and generate a report. Export Markdown, printable HTML or an email draft (`.eml`). No email is sent automatically. Assign and complete tracked actions.
9. **Settings:** choose briefing day/time, IANA time zone, monitoring frequency, discovery refresh and monthly audit day.
10. **Stress test:** add two unrelated companies; compare questions, source queries and reports. Change one company's priorities in Profile, inspect source reassessment, and review newly proposed sources.

## Open the included real collection snapshot

Stop the server first. In an **empty** workspace:

```text
python scripts/load_demo.py
```

Use the Python executable in your virtual environment. The script refuses to overwrite an existing company database. The snapshot contains observed public-source records with evidence links, explicitly labelled demonstration context and saved reports. See `demo/VALIDATION.md` for measured counts, failures and incomplete targets. It is a historical collection, not a promise that a source is still accessible or that all events are recent.

## Project layout

| File / directory | Responsibility |
|---|---|
| `app/main.py` | REST API, validation, exports, local web application |
| `app/static/` | Responsive dashboard, forms, filters and action tracking |
| `app/schema.sql`, `app/db.py` | SQLite schema, history and database access |
| `app/web.py` | URL safety, robots, throttling, extraction and free search |
| `app/ai.py` | Local Ollama structured JSON adapter |
| `app/intelligence.py` | Company understanding, adaptive questions and ranking |
| `app/service.py` | Discovery, approvals, crawling, imports and monthly audit |
| `app/reports.py` | Evidence-led brief generation and tracked actions |
| `app/jobs.py` | Persistent due times, dispatch and run/failure logs |
| `tests/` | Isolated tests; fixture events never enter the real demo |
| `demo/` | Observed collection snapshot, sample reports and measured validation |
| `docs/` | Architecture, cost statement and demo/submission guide |

Interactive API documentation: **http://127.0.0.1:8000/docs**.

## Tests

```text
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Tests use temporary databases and labelled test fixtures. They cover confidential answers and edits, different company questions, source approval, redirect/robots restrictions, deduplication and change history, dates and evidence, all four upload formats, ranking, old/undated news exclusions, context changes, schedule persistence, real timer execution, run failure visibility, exports and HTML sanitisation.

## Scheduling and deployment

Run **one** application process. The scheduler dispatches persistent due times every 15 seconds. Weekly jobs collect approved sources then generate a brief; monthly jobs independently check source health and propose additions/removals. Monitoring and discovery refresh have separate cadences. Stopping the computer stops execution; overdue due times are picked up after restart. Interrupted jobs are marked failed for review and manual rerun. No external task service is required.

Docker is optional: `docker compose up --build`. The port is bound to localhost. For Ollama in Docker, ensure the host server accepts the container connection; the normal Windows setup is simpler.

This is a **single-user local application**. It does not implement user accounts or tenant authentication. Do not expose it directly to the public Internet. A shared deployment needs authentication, a secret manager, stronger network egress controls and an always-running single scheduler. The assignment permits documented local setup; no public deployment is claimed.

## Reliability and honest limits

- Free search can time out, rate-limit or change results. A bounded child process caps each search at 25 seconds. Add a known public feed manually when discovery fails; search snippets alone never become intelligence records.
- Fetches stop for robots denial, inaccessible robots, access controls and failed HTTP responses. There is no login automation, CAPTCHA bypass or stealth scraping.
- URL validation rejects private/reserved addresses and revalidates redirects. On ordinary machines, DNS checks are mandatory. `TRUSTED_EGRESS_PROXY=1` is only for a controlled outbound proxy that itself blocks private networks; leave it off locally. DNS rebinding cannot be fully eliminated by application checks alone; shared deployments need network egress restrictions.
- A new undated page is a **baseline observation**, not a newly happened event. Publication dates are never fabricated from discovery time. HTML changes are labelled “change detected”, not independent confirmation of a business event.
- Source reliability, evidence strength and strategic relevance are separate. Human “reviewed” status needs a written note; AI never declares a record verified.
- Sparse evidence produces sparse reports. If fewer than five developments or three opportunities are supported, the report states the gap rather than inventing items.
- No browser rendering is used by the crawler. JavaScript-only pages may be unavailable. PDF imports require selectable text; legacy XLS must be converted to XLSX.
- Internal keyword counts are review aids, not validated sentiment or prevalence estimates. Rule-based impact/action suggestions need founder review.
- Exports contain only selected evidence snippets. Keep original source links, independently check regulatory claims, and review source permissions before ongoing monitoring.
- Optional interview answers in the demonstration are hypotheses for testing, **not statements by real founders**.

## GitHub handoff

Create an empty repository in your GitHub account, then use:

```text
git init
git add .
git commit -m "Build Signal Stack company intelligence application"
git branch -M main
git remote add origin YOUR_REPOSITORY_URL
git push -u origin main
```

`.gitignore` excludes `.env`, your working database and private uploads. Review the demo snapshot before sharing. No GitHub repository or hosted URL was created automatically.
