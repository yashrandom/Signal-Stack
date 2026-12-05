from datetime import datetime, timedelta, timezone
from . import db, intelligence as intel, web

def safe(text):
    return str(text).replace('\n', ' ').replace('[', '(').replace(']', ')').replace('<', '').replace('>', '')

def get_signals(cid):
    rows = db.query('SELECT s.*,x.name source_name,x.reliability,x.competitor FROM signals s JOIN sources x ON s.source_id=x.id WHERE s.company_id=? ORDER BY s.score DESC,s.discovered_at DESC', (cid,))
    for r in rows:
        r['analysis'] = db.unpack(r['analysis'])
    return rows

def build(cid, days=7):
    company = db.company(cid)
    start = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec='seconds')
    all_signals = get_signals(cid)
    # Do not use discovery date to turn old/undated content into current news.
    current = [s for s in all_signals if s['discovered_at'] >= start and
               ((s['published_at'] and s['published_at'] >= start) or s['event_type'] in ('changed_content', 'internal_observation'))]
    baseline = [s for s in all_signals if s not in current and s['discovered_at'] >= start][:10]
    meaningful = [s for s in current if s['analysis']['strategic_relevance'] >= 35]
    # Recompute stale interpretations from retained evidence only, never the deleted full document.
    for s in meaningful + baseline:
        if s['analysis'].get('context_changed'):
            source = db.query('SELECT * FROM sources WHERE id=?', (s['source_id'],), one=True)
            a, score = intel.analyse(company, source, {'title': s['title'], 'text': s['snippet'], 'published_at': s['published_at'],
                                                       'evidence_kind': 'retained_excerpt'}, s['event_type'])
            a['reanalysed_from_excerpt'] = True
            db.execute('UPDATE signals SET analysis=?,score=? WHERE id=?', (db.dump(a), score, s['id']))
            s['analysis'], s['score'] = a, score
    meaningful.sort(key=lambda s: s['score'], reverse=True)
    sources = db.query("SELECT * FROM sources WHERE company_id=? AND status='approved'", (cid,))
    failed = [s for s in sources if s['health'] == 'failed']
    used = {}
    def evidence(s):
        used[s['id']] = s
        return f'[S{s["id"]}]'
    def item(s):
        a = s['analysis']
        change = 'Change detected; substantive event not independently confirmed. ' if s['event_type'] == 'changed_content' else ''
        return (f'- **{safe(s["title"])}** {evidence(s)} — score {s["score"]}/100; {safe(s["verification"])}.\n'
                f'  Evidence: original source and captured excerpt in the source appendix.\n'
                f'  Interpretation: {change}{safe(a["why_it_matters"])}\n'
                f'  Next step: {safe(a["action"])} Owner: {safe(a["owner"])}.\n'
                + (f'  Customer language indication: {a.get("sentiment", "unclear")}; not a representative sentiment measure.\n' if s['category'] == 'customers' else ''))
    lines = [f'# Monday Morning Brief — {safe(company["name"])}',
             f'Generated: {db.now()} | Observation window: {start[:10]} onward',
             f'Business priorities: {safe(company["profile"].get("context") or "Not yet confirmed by founder")}',
             f'Coverage: {len(sources)} approved sources; {len(failed)} currently failing; {len(meaningful)} relevant developments in this window.',
             'Source-reported information is not independent verification. Strategic interpretations are conditional. Undated pages and old publications are baseline context, not this week’s news.',
             '## Executive Summary']
    if meaningful:
        lines.extend(item(s) for s in meaningful[:5])
        if len(meaningful) < 5:
            lines.append(f'Only {len(meaningful)} meaningful developments were supported; no additional headlines were manufactured.')
    else:
        lines.append('No meaningful recent developments were verified by this collection. Review coverage gaps and baseline context below.')
    for category, heading in [('customers', 'Customer Signals'), ('competitors', 'Competitor Intelligence'), ('market', 'Market Intelligence'), ('internal', 'Internal Business Intelligence')]:
        lines.append('## ' + heading)
        category_rows = [s for s in meaningful if s['category'] == category]
        lines.extend(item(s) for s in category_rows[:8])
        if not category_rows:
            lines.append('No meaningful recent development collected in this category.')
        if category == 'internal':
            if not any(s['category'] == 'internal' for s in all_signals):
                lines.append('No internal files supplied. CRM, customer feedback, sales patterns and lost-deal conclusions cannot be inferred.')
            else:
                # Recurrence is explicit counts, not a fabricated sentiment statistic.
                tags = {'objections': ('expensive', 'cost', 'objection'), 'lost-deal reasons': ('lost', 'competitor'),
                        'product requests': ('request', 'feature', 'need'), 'operational issues': ('delay', 'error', 'issue'),
                        'sales patterns': ('won', 'closed', 'conversion', 'pipeline', 'revenue')}
                internal = [s for s in all_signals if s['category'] == 'internal' and s['discovered_at'] >= start]
                for label, terms in tags.items():
                    hits = [s for s in internal if label in s['analysis'].get('internal_tags', []) or any(t in (s['title'] + ' ' + s['snippet']).lower() for t in terms)]
                    if hits:
                        lines.append(f'- {label}: {len(hits)} uploaded records contain matching terms. ' + ', '.join(evidence(s) for s in hits[:8]) + '. Keyword counts require review; they are not prevalence estimates.')
    opportunities = [s for s in meaningful if s['analysis']['direction'] == 'opportunity'][:5]
    lines.append('## Opportunities Identified')
    for s in opportunities:
        a = s['analysis']
        lines.append(f'- **{safe(s["title"])}** {evidence(s)}\n  Potential impact: {safe(a["why_it_matters"])}\n  Next step: {safe(a["action"])}\n  Priority: {"High" if s["score"] >= 65 else "Medium"}; owner: {safe(a["owner"])}.')
    if len(opportunities) < 3:
        lines.append(f'Only {len(opportunities)} evidence-supported opportunities identified. The target of three is unmet; insufficient evidence is not filled with invented opportunities.')
    lines.append('## Risks & Threats')
    threats = [s for s in meaningful if s['analysis']['direction'] == 'threat'][:5]
    lines.extend(item(s) for s in threats)
    if not threats:
        lines.append('No evidence-supported current threats identified in the collected material. This does not establish that no risks exist.')
    if failed:
        lines.append('Coverage risk: ' + '; '.join(safe(s['name']) + ' (' + safe(s['last_error']) + ')' for s in failed[:8]))
    lines.append('## Recommended Actions for This Week')
    actions = meaningful[:5]
    for s in actions:
        a = s['analysis']
        lines.append(f'- **{safe(a["owner"])}** — {safe(a["action"])} Reason: {safe(a["why_it_matters"])} {evidence(s)} Priority: {"High" if s["score"] >= 65 else "Medium"}.')
    if not actions:
        lines.append('Improve evidence coverage: review failed sources, approve relevant pending feeds and supply internal business records before making new strategic claims.')
    lines.append('## What We Should Watch')
    watch = [s for s in current if s not in meaningful][:3] + baseline[:5]
    if not watch:
        lines.append('No additional evidence-backed watch items collected.')
    for s in watch:
        lines.append(f'- {safe(s["title"])} {evidence(s)} — {safe(s["event_type"])}; publication: {s["published_at"] or "unknown"}. Validate relevance and monitor for a dated, substantive change.')
    lines += ['## Source Appendix', 'Reliability = judgement about publisher; evidence strength = quality of captured material; relevance = strategic fit. None is a probability that a claim is true.']
    for s in used.values():
        a = s['analysis']
        lines.append(f'### S{s["id"]} — {safe(s["source_name"])}\n'
                     f'- Original: [{safe(s["title"])}]({s["url"]})\n'
                     f'- Published: {s["published_at"] or "Unknown; never inferred from crawl time"}\n'
                     f'- Discovered: {s["discovered_at"]}\n'
                     f'- Evidence: “{safe(s["snippet"])}”\n'
                     f'- Status: {safe(s["verification"])}; capture: {a["evidence_kind"]}; interpretation engine: {a["engine"]}\n'
                     f'- Reliability: {a["source_reliability"]}/100; evidence strength: {a["evidence_strength"]}/100; relevance: {a["strategic_relevance"]}/100\n'
                     f'- Ranking: {a["score_explanation"]}')
    markdown = '\n\n'.join(lines) + '\n'
    mode = 'ollama' if any(s['analysis']['engine'] == 'ollama' for s in used.values()) else 'rules'
    bid = db.execute('INSERT INTO briefs(company_id,created_at,period_start,markdown,signal_ids,mode) VALUES(?,?,?,?,?,?)',
                      (cid, db.now(), start, markdown, db.dump(list(used)), mode))
    for s in actions:
        a = s['analysis']
        db.execute('INSERT INTO actions(company_id,brief_id,signal_id,title,owner,priority) VALUES(?,?,?,?,?,?)',
                   (cid, bid, s['id'], a['action'], a['owner'], 'high' if s['score'] >= 65 else 'medium'))
    return {'brief_id': bid, 'meaningful_records': len(meaningful), 'opportunities': len(opportunities), 'mode': mode}
