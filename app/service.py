import csv
import io
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from . import ai, config, db, intelligence as intel, web

CATEGORIES = ('customers', 'competitors', 'market', 'internal')
DEFAULT_SETTINGS = {'timezone': 'Asia/Kolkata', 'brief_day': 'mon', 'brief_time': '09:00',
                    'monitor_hours': 24, 'refresh_days': 7, 'audit_day': 1, 'enabled': True}

def create_company(name, website):
    website = web.public_url(website)
    cid = db.execute('INSERT INTO companies(name,website,profile,settings,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                     (name.strip(), website, db.dump({'research_status': 'Research pending', 'keywords': [], 'context': ''}),
                      db.dump(DEFAULT_SETTINGS), db.now(), db.now()))
    return cid

def research(cid):
    company = db.company(cid)
    try:
        document = web.parse_document(web.fetch(company['website']))
        profile = intel.research_profile(company['name'], document)
        profile['context'] = company['profile'].get('context', '')
        if 'interview' in company['profile']:
            profile['interview'] = company['profile']['interview']
        profile['suggested_feeds'] = document['feeds']
        db.execute('UPDATE companies SET profile=?,updated_at=? WHERE id=?', (db.dump(profile), db.now(), cid))
        return profile
    except Exception as exc:
        profile = company['profile']
        profile['research_status'] = 'Unavailable: ' + str(exc)[:300]
        db.execute('UPDATE companies SET profile=? WHERE id=?', (db.dump(profile), cid))
        raise

def update_profile(cid, changes):
    c = db.company(cid)
    before = c['profile'].copy()
    after = {**before, **changes}
    db.execute('UPDATE companies SET profile=?,updated_at=? WHERE id=?', (db.dump(after), db.now(), cid))
    changed = []
    for s in db.query("SELECT * FROM sources WHERE company_id=? AND status!='removed'", (cid,)):
        value = intel.relevance(after, s['name'] + ' ' + s['reason'])
        db.execute('UPDATE sources SET relevance=? WHERE id=?', (value, s['id']))
        if abs(value - s['relevance']) >= 15 or value < 25:
            changed.append({'source_id': s['id'], 'name': s['name'], 'before': s['relevance'], 'after': value,
                            'recommendation': 'Review removal or pause' if value < 25 else 'Review priority'})
    # Re-score saved evidence under new business context; keep each old brief immutable.
    for s in db.query('SELECT * FROM signals WHERE company_id=?', (cid,)):
        a = db.unpack(s['analysis'])
        a['strategic_relevance'] = intel.relevance(after, s['title'] + ' ' + s['snippet'])
        a['relevance'] = a['strategic_relevance']
        a['factors']['relevance'] = a['relevance']
        a['context_changed'] = True
        # Prior AI interpretation can be stale: display explicit review marker until reanalysis.
        a['context_notice'] = 'Profile changed; reanalyse evidence before relying on the previous interpretation.'
        weights = {'relevance': .30, 'impact': .25, 'urgency': .15, 'reliability': .15, 'recency': .10, 'novelty': .05}
        score = round(sum(a['factors'][k] * weights[k] for k in weights), 1)
        a['score_explanation'] = ' + '.join(f'{k} {a["factors"][k]}×{weights[k]:.2f}' for k in weights)
        db.execute('UPDATE signals SET score=?,analysis=? WHERE id=?', (score, db.dump(a), s['id']))
    explanation = {'changed_fields': list(changes), 'source_reassessment': changed,
                   'next_step': 'Discovery will propose new sources; approval is required before crawling them.'}
    db.execute('INSERT INTO profile_changes(company_id,created_at,before_profile,after_profile,explanation) VALUES(?,?,?,?,?)',
               (cid, db.now(), db.dump(before), db.dump(after), db.dump(explanation)))
    # Discard only unanswered cached questions so next question reflects new context.
    db.execute("DELETE FROM answers WHERE company_id=? AND answer='' AND skipped=0", (cid,))
    return explanation

def next_question(cid):
    c = db.company(cid)
    rows = db.query('SELECT * FROM answers WHERE company_id=? ORDER BY slot', (cid,))
    for slot in range(1, 11):
        row = next((a for a in rows if a['slot'] == slot), None)
        if row and (row['answer'] or row['skipped']):
            continue
        if row:
            return row
        question, engine = intel.interview_question(c, rows, slot)
        db.execute('INSERT OR IGNORE INTO answers(company_id,slot,question,engine,updated_at) VALUES(?,?,?,?,?)',
                   (cid, slot, question, engine, db.now()))
        return db.query('SELECT * FROM answers WHERE company_id=? AND slot=?', (cid, slot), one=True)
    return {'complete': True, 'count': 10}

def answer_question(cid, slot, answer, skipped=False, followup_answer=None):
    c = db.company(cid)
    row = db.query('SELECT * FROM answers WHERE company_id=? AND slot=?', (cid, slot), one=True)
    if not row:
        raise ValueError('Generate this question first')
    if followup_answer is not None:
        db.execute('UPDATE answers SET followup_answer=?,updated_at=? WHERE id=?', (followup_answer, db.now(), row['id']))
    else:
        if not skipped and not answer.strip():
            raise ValueError('Answer the question or select Skip confidential')
        followup = '' if skipped else intel.followup(c, answer)
        db.execute('UPDATE answers SET answer=?,skipped=?,followup=?,followup_answer=?,updated_at=? WHERE id=?',
                   ('' if skipped else answer.strip(), int(skipped), followup, '', db.now(), row['id']))
    rows = db.query('SELECT * FROM answers WHERE company_id=? ORDER BY slot', (cid,))
    profile = c['profile']
    profile['interview'] = {intel.TOPICS[a['slot'] - 1]: {'answer': a['answer'], 'skipped': bool(a['skipped']),
                                                     'followup_answer': a['followup_answer']} for a in rows}
    profile['keywords'] = list(dict.fromkeys(profile.get('keywords', [])[:8] + intel.keywords(' '.join(a['answer'] for a in rows), 8)))
    db.execute('UPDATE companies SET profile=?,updated_at=? WHERE id=?', (db.dump(profile), db.now(), cid))
    # Already answered questions remain editable; only future unanswered questions regenerate.
    db.execute("DELETE FROM answers WHERE company_id=? AND slot>? AND answer='' AND skipped=0", (cid, slot))
    return db.query('SELECT * FROM answers WHERE company_id=? AND slot=?', (cid, slot), one=True)

def add_source(cid, name, url, category, reason, competitor='', reliability=50, discovered_via='User added'):
    db.company(cid)
    if category not in CATEGORIES:
        raise ValueError('Invalid category')
    url = web.canonical(url)
    existing = db.query('SELECT * FROM sources WHERE company_id=? AND url=?', (cid, url), one=True)
    if existing:
        return existing['id']
    return db.execute('INSERT INTO sources(company_id,name,url,category,reason,competitor,reliability,discovered_via,relevance,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (cid, name[:250], url, category, reason[:1000], competitor[:150], reliability, discovered_via,
                        intel.relevance(db.company(cid)['profile'], name + ' ' + reason), db.now()))

def discover(cid):
    c = db.company(cid)
    p = c['profile']
    context = intel.domain_context(p)
    priority = ' '.join(intel.keywords(p.get('context', ''), 4))
    plan = ai.ask(ai.SearchPlan, 'Create public web search queries to discover problem-focused customer communities, official competing providers and authoritative regulatory/industry updates. Do not return URLs or invented names.',
                  {'company': c['name'], 'profile': p}) or {
        'customer_queries': [context['customer'] + ' forum discussion', context['customer'] + ' feedback community'],
        'competitor_queries': [c['name'] + ' alternatives ' + context['competitor'] + ' official', context['competitor'] + ' official website'],
        'market_queries': [context['market'] + ' official news updates', context['market'] + ' ' + priority + ' news RSS']}
    ids, errors = [], []
    competitors = set()
    own = urlsplit(c['website']).netloc.removeprefix('www.')
    exclude = ('wikipedia.org', 'linkedin.com', 'facebook.com', 'youtube.com', 'xranks.com', 'g2.com', 'capterra.com', 'gartner.com', 'forbes.com', 'reddit.com', 'quora.com', 'alternativeto.net')
    for category, key in [('competitors', 'competitor_queries'), ('customers', 'customer_queries'), ('market', 'market_queries')]:
        for query in plan[key]:
            try:
                rows = web.search(query, 10)
            except web.FetchError as exc:
                errors.append(str(exc))
                continue
            for r in rows:
                host = urlsplit(r['url']).netloc.removeprefix('www.')
                if host == own:
                    continue
                competitor = ''
                if category == 'competitors':
                    if host in competitors or len(competitors) >= 10 or any(host == x or host.endswith('.' + x) for x in exclude):
                        continue
                    # Comparison articles are discovery evidence, not competitors themselves.
                    if any(k in (r['title'] + ' ' + urlsplit(r['url']).path).lower() for k in ('alternatives', 'competitors', '/compare', '/best-', 'top 10', 'top 20')):
                        continue
                    competitor = host
                    competitors.add(host)
                reason = f'Discovered for “{query}”. Candidate evidence: {web.short(r["snippet"], 35)}. '
                reason += {'customers': 'Track customer problems and unmet needs; not a representative sentiment sample.',
                           'competitors': 'Candidate substitute for the same customer job; confirm overlap before approval.',
                           'market': 'Check applicability to business priorities; favour primary issuers over commentary.'}[category]
                reliability = 85 if host.endswith(('.gov', '.gov.uk', '.gc.ca', '.edu')) or '.gov.' in host else 55
                sid = add_source(cid, r['title'], r['url'], category, reason, competitor, reliability, f'Free search: {query}')
                ids.append(sid)
    return {'proposed': len(set(ids)), 'source_ids': list(dict.fromkeys(ids)), 'search_plan': plan, 'errors': errors,
            'notice': 'Search results are unverified source candidates, not intelligence records. Review scope, terms and update cadence before approval.'}

def approve_source(sid, status, terms_reviewed=False):
    if status not in ('approved', 'paused', 'removed', 'pending'):
        raise ValueError('Invalid source status')
    s = db.query('SELECT * FROM sources WHERE id=?', (sid,), one=True)
    if not s:
        raise ValueError('Source not found')
    if status == 'approved' and not (terms_reviewed or s['terms_reviewed']):
        raise ValueError('Review source relevance and access terms before approving')
    db.execute('UPDATE sources SET status=?,terms_reviewed=? WHERE id=?', (status, int(terms_reviewed or s['terms_reviewed']), sid))

def ingest_record(cid, source, record):
    fingerprint = web.content_hash(record['title'] + ' ' + record['text'])
    existing = db.query('SELECT * FROM signals WHERE company_id=? AND (content_hash=? OR (url=? AND content_hash=?))',
                        (cid, fingerprint, record['url'], fingerprint), one=True)
    if existing:
        db.execute('UPDATE signals SET duplicate_count=duplicate_count+1 WHERE id=?', (existing['id'],))
        return False
    # Syndication dedup: identical headline on another URL is an observation, not independent corroboration.
    prior_title = db.query('SELECT * FROM signals WHERE company_id=? AND lower(title)=lower(?) AND url!=?', (cid, record['title'], record['url']), one=True)
    if prior_title:
        db.execute('UPDATE signals SET duplicate_count=duplicate_count+1 WHERE id=?', (prior_title['id'],))
        return False
    prior_url = db.query('SELECT id FROM signals WHERE company_id=? AND url=?', (cid, record['url']), one=True)
    if source['category'] == 'internal':
        event_type = 'internal_observation'
    elif prior_url:
        event_type = 'changed_content'
    elif record.get('published_at'):
        event_type = 'published_item'
    else:
        event_type = 'baseline_observation'
    analysis, score = intel.analyse(db.company(cid), source, record, event_type, 60 if prior_url else 100)
    verification = 'internal_reported' if source['category'] == 'internal' else 'source_reported'
    with db.connection() as con:
        inserted = con.execute('INSERT OR IGNORE INTO signals(company_id,source_id,category,title,url,published_at,discovered_at,snippet,content_hash,event_type,verification,analysis,score) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (cid, source['id'], source['category'], record['title'][:300], record['url'], record.get('published_at'), db.now(),
                    web.short(record['text']), fingerprint, event_type, verification, db.dump(analysis), score)).rowcount
    return bool(inserted)

def crawl_source(sid):
    source = db.query('SELECT * FROM sources WHERE id=?', (sid,), one=True)
    if not source or source['status'] != 'approved' or not source['terms_reviewed']:
        raise ValueError('Source must be approved before collection')
    if source['category'] == 'internal':
        return {'status': 'skipped', 'new_records': 0, 'duplicates': 0}
    started = db.now()
    new, duplicates, message = 0, 0, ''
    try:
        doc = web.fetch(source['url'])
        parsed = web.parse_document(doc)
        for record in parsed['records']:
            if ingest_record(source['company_id'], source, record):
                new += 1
            else:
                duplicates += 1
        digest = web.content_hash(' '.join(r['text'] for r in parsed['records']))
        db.execute('UPDATE sources SET health=?,last_checked=?,last_new=CASE WHEN ?>0 THEN ? ELSE last_new END,last_hash=?,last_error=NULL,duplicates=duplicates+? WHERE id=?',
                   ('healthy', db.now(), new, db.now(), digest, duplicates, sid))
        # Follow-on pages/feed URLs require separate approval; no uncontrolled crawling.
        additions = [{'url': u, 'title': parsed['title'] + ' feed'} for u in parsed['feeds']]
        additions += [l for l in parsed['links'] if urlsplit(l['url']).netloc == urlsplit(doc['url']).netloc
                      and any(k in (l['title'] + ' ' + l['url']).lower() for k in ('news', 'blog', 'update', 'press', 'pricing', 'release'))][:8]
        for item in additions[:8]:
            add_source(source['company_id'], item['title'], item['url'], source['category'],
                       'Discovered on an approved source; monitor relevant updates. Parent reason: ' + source['reason'],
                       source['competitor'], source['reliability'], 'Link from ' + source['url'])
        status = 'success'
    except Exception as exc:
        status, message = 'failed', str(exc)[:500]
        db.execute('UPDATE sources SET health=?,last_checked=?,last_error=? WHERE id=?', ('failed', db.now(), message, sid))
    db.execute('INSERT INTO crawls(company_id,source_id,started_at,status,new_records,duplicates,message) VALUES(?,?,?,?,?,?,?)',
               (source['company_id'], sid, started, status, new, duplicates, message))
    return {'source_id': sid, 'status': status, 'new_records': new, 'duplicates': duplicates, 'message': message}

def monitor(cid):
    results = []
    sources = db.query("SELECT * FROM sources WHERE company_id=? AND status='approved' AND category!='internal'", (cid,))
    # Small bounded pool across sources; host-specific pacing is still enforced.
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda source: crawl_source(source['id']), sources))
    return {'sources': len(results), 'success': sum(r['status'] == 'success' for r in results),
            'failed': sum(r['status'] == 'failed' for r in results), 'new_records': sum(r['new_records'] for r in results),
            'duplicates': sum(r['duplicates'] for r in results), 'results': results}

def parse_upload(filename, content):
    suffix = Path(filename).suffix.lower()
    if len(content) > config.MAX_UPLOAD:
        raise ValueError('Upload limit is 10 MB')
    records = []
    if suffix == '.csv':
        reader = csv.DictReader(io.StringIO(content.decode('utf-8-sig')))
        if not reader.fieldnames:
            raise ValueError('CSV requires a header row')
        for i, row in enumerate(reader):
            if i >= 1000:
                raise ValueError('Maximum 1,000 rows per import; split large exports')
            records.append((f'row-{i+2}', '; '.join(f'{k}: {v}' for k, v in row.items() if k and v)))
    elif suffix == '.xlsx':
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            for sheet in book:
                rows = sheet.iter_rows(values_only=True)
                headers = next(rows, ())
                for i, row in enumerate(rows):
                    if len(records) >= 1000:
                        raise ValueError('Maximum 1,000 rows per import')
                    records.append((f'{sheet.title}-row-{i+2}', '; '.join(f'{k}: {v}' for k, v in zip(headers, row) if v is not None)))
        finally:
            book.close()
    elif suffix == '.pdf':
        from pypdf import PdfReader
        pdf = PdfReader(io.BytesIO(content))
        if len(pdf.pages) > 100:
            raise ValueError('Maximum 100 PDF pages per import')
        for i, page in enumerate(pdf.pages):
            records.append((f'page-{i+1}', page.extract_text() or ''))
    elif suffix in ('.txt', '.md'):
        text = content.decode('utf-8-sig')
        records = [(f'paragraph-{i+1}', p.strip()) for i, p in enumerate(re.split(r'\n\s*\n', text)) if p.strip()]
        if len(records) > 1000:
            raise ValueError('Maximum 1,000 paragraphs per import')
    else:
        raise ValueError('Supported formats: CSV, XLSX, PDF, TXT, MD. Convert legacy XLS to XLSX.')
    records = [(locator, text[:20000]) for locator, text in records if text.strip()]
    if not records:
        raise ValueError('No extractable text found. Scanned PDFs require OCR before upload.')
    return records

def upload(cid, filename, content):
    db.company(cid)
    records = parse_upload(filename, content)
    name = Path(filename.replace('\\', '/')).name
    digest = web.content_hash(content.hex())
    url = 'internal://' + digest + '/' + name
    prior = db.query("SELECT id FROM sources WHERE company_id=? AND url LIKE ?", (cid, 'internal://' + digest + '/%'), one=True)
    if prior:
        return {'source_id': prior['id'], 'imported': 0, 'duplicates': len(records)}
    sid = db.execute("INSERT INTO sources(company_id,name,url,category,reason,reliability,status,terms_reviewed,health,last_checked,created_at) VALUES(?,?,?,'internal',?,70,'approved',1,'healthy',?,?)",
                      (cid, name, url, 'User-supplied business information; statements are internal-reported, not independently verified.', db.now(), db.now()))
    folder = config.DATA / 'uploads'
    folder.mkdir(exist_ok=True)
    (folder / f'{sid}{Path(name).suffix.lower()}').write_bytes(content)
    source = db.query('SELECT * FROM sources WHERE id=?', (sid,), one=True)
    count = 0
    for locator, text in records:
        record = {'title': f'{name} · {locator}', 'url': f'/api/uploads/{sid}#{locator}', 'text': text,
                  'published_at': None, 'evidence_kind': 'upload'}
        count += int(ingest_record(cid, source, record))
    return {'source_id': sid, 'imported': count, 'duplicates': len(records) - count}

def audit(cid):
    def inspect(s):
        try:
            web.fetch(s['url'])
            health, reason = 'healthy', ''
        except Exception as exc:
            health, reason = 'failed', str(exc)[:250]
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(s['last_new'] or s['created_at'])).days
        rec = 'Keep'
        if health == 'failed': rec = 'Review removal: inaccessible or blocked'
        elif s['relevance'] < 25: rec = 'Review removal: low strategic relevance'
        elif age >= 30: rec = 'Review cadence: no new records for 30 days'
        elif s['duplicates'] > 10: rec = 'Review overlap: frequent duplicate observations'
        db.execute('UPDATE sources SET health=?,last_checked=?,last_error=? WHERE id=?', (health, db.now(), reason or None, s['id']))
        return {'source_id': s['id'], 'name': s['name'], 'url': s['url'], 'health': health,
                        'days_without_new': age, 'duplicates': s['duplicates'], 'relevance': s['relevance'],
                        'recommendation': rec, 'reason': reason}
    sources = db.query("SELECT * FROM sources WHERE company_id=? AND status='approved' AND category!='internal'", (cid,))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(inspect, sources))
    discovery = discover(cid)
    report = {'sources': results, 'discovery': discovery, 'note': 'Recommendations only. Sources are never silently approved or removed.'}
    db.execute('INSERT INTO audits(company_id,created_at,report) VALUES(?,?,?)', (cid, db.now(), db.dump(report)))
    return report
