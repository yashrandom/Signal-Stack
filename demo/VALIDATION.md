# Demonstration validation — 5 December 2026

This package includes a functioning local application and an observed public-source snapshot. **It is not represented as a fully completed assignment submission.** The snapshot used the explicitly labelled rules fallback, not a running local LLM. Search candidates and hypotheses are not counted as collected evidence.

## Measured outputs

| Company | Approved sources | Healthy approved sources at last check | Actual evidence records | Answered/skipped main questions | Approved competitor candidates | Competitors with collected evidence |
|---|---:|---:|---:|---:|---:|---:|
| MeetUniversity | 23 | 15 | 40 | 10 | 10 | 5 |
| Shopify | 2 | 2 | 21 | 10 | 0 | 0 |
| Tesla | 2 | 1 | 20 | 10 | 0 | 0 |

All records above came from the application crawler's actual HTTP responses, including RSS/Atom entries and readable web pages. Search snippets were never promoted to developments. Some observations are undated baselines or older publications. They are not all recent news, and “source reported” is not independent verification. Syndicated/unchanged observations are counted as duplicates rather than new intelligence.

## Executed verification

- **31 automated tests passed.** See `test_results.txt`. Test fixtures use temporary databases and do not appear in the figures above.
- **7 browser acceptance workflows passed.** See `ui_test_results.json`: interview/follow-up, source approval/pause, CSV import, evidence review, report/action tracking, settings and mobile rendering.
- All nine dashboard screens opened in Chromium without JavaScript errors. Current-data screenshots are included.
- A real scheduled timer callback executed in a test. Weekly/monthly due times, timezone conversion, persisted overdue times, weekly partial-failure handling and monthly approval preservation are covered by tests.
- An actual monthly MeetUniversity source-health audit was run and saved. It reported partial coverage due to source/search failures. No failed source was silently treated as healthy.
- Three generated sample reports are included in Markdown and printable HTML. The report archive is also in the demo database.
- A Shopify context change from small merchants to a hypothetical European B2B wholesale scenario reduced several source relevance scores. The before/after profile and explanation are in `context_change.json`. A new discovery query was attempted but timed out; `context_change_discovery.json` records the limitation.

## Targets met and outstanding work

| Assignment target | Observed status |
|---|---|
| Local working frontend and backend | Implemented and exercised; source code and setup included |
| MeetUniversity plus two different industries | Education, commerce software and energy/transport configurations included |
| Real MeetUniversity company research | Website fetched and source-labelled observations saved |
| Additional company research | Shopify homepage fetched; Tesla homepage and investor page returned HTTP 403. Tesla context remains an explicit hypothesis rather than invented research |
| 10-question adaptive interview | Implemented for each company; demo answers are test assumptions, never real founder statements |
| Four functioning categories | External collection plus tested CSV/XLSX/PDF/text internal import; no actual private business export was supplied |
| At least 20 MeetUniversity approved sources | 23 approved; several are blocked/unavailable. Approval does not imply successful collection |
| 5–10 competitors | 10 approved MeetUniversity candidates; five have successfully collected source evidence. Validate commercial overlap before final submission |
| At least 30 actual records | 81 actual collected records across three companies |
| Three complete report structures | Included; sparse categories and insufficient opportunities are explicitly disclosed |
| At least three actionable opportunities per report | Unmet in the observed window; the code deliberately does not manufacture opportunities |
| Weekly scheduling and monthly audit | Implemented; automated checks and actual monthly audit evidence included. Keep the app running |
| Context-change source reassessment | Demonstrated; fresh candidate discovery failed under the free search limit and needs a local retry |
| Live local AI inference | Not exercised in this environment; install/pull Ollama and validate before final AI demo |
| GitHub repository / hosted URL | Source is ready to place in your repository; no repository or public deployment was created |
| 5–10-minute recorded submission demo | Not included; a timed recording guide is supplied |

## Collection limits

Robots denials, HTTP 403/429/503 responses, over-limit responses and JavaScript-only pages remain visible in source history. The crawler does not bypass them. Free search succeeded for some queries and timed out for others. Review source access terms again for your intended ongoing use. Some feed sources were added through the source manager after manual public-feed discovery; this is recorded in their provenance rather than claimed as autonomous discovery.

The snapshot includes only public excerpts and hypothetical interview answers. No synthetic news events or private company feedback were inserted. The synthetic CSV/PDF/Excel cases exist only in isolated automated tests.
