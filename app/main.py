import html
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import bleach
import markdown
from fastapi import FastAPI, BackgroundTasks, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import config, db, ai, service, reports, jobs

@asynccontextmanager
async def lifespan(app):
    db.init()
    jobs.start()
    yield
    jobs.stop()

app = FastAPI(title='Signal Stack', version='1.0.0', lifespan=lifespan)
app.mount('/static', StaticFiles(directory=config.ROOT / 'app/static'), name='static')

@app.middleware('http')
async def local_safety(request: Request, call_next):
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        origin = request.headers.get('origin')
        if origin and urlsplit(origin).netloc != request.headers.get('host'):
            return JSONResponse({'detail': 'Cross-origin writes are not allowed'}, status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    return response

@app.exception_handler(ValueError)
async def invalid(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=400)

@app.get('/')
def index():
    return FileResponse(config.ROOT / 'app/static/index.html')

@app.get('/api/health')
def health():
    return {'ok': True, 'ai': ai.health(), 'scheduler': jobs.scheduler.running}

class CompanyInput(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    website: str = Field(min_length=8, max_length=1000)

@app.get('/api/companies')
def companies():
    return db.query('SELECT id,name,website FROM companies ORDER BY id')

@app.post('/api/companies', status_code=201)
def new_company(body: CompanyInput, tasks: BackgroundTasks):
    cid = service.create_company(body.name, body.website)
    jobs.configure(cid)
    tasks.add_task(jobs.run, cid, 'research')
    return {'id': cid}

@app.get('/api/companies/{cid}')
def company_detail(cid: int):
    c = db.company(cid)
    c['counts'] = {
        'sources': db.query("SELECT count(*) n FROM sources WHERE company_id=? AND status='approved'", (cid,), one=True)['n'],
        'signals': db.query('SELECT count(*) n FROM signals WHERE company_id=?', (cid,), one=True)['n'],
        'briefs': db.query('SELECT count(*) n FROM briefs WHERE company_id=?', (cid,), one=True)['n'],
        'answered': db.query("SELECT count(*) n FROM answers WHERE company_id=? AND (answer!='' OR skipped=1)", (cid,), one=True)['n'],
    }
    c['changes'] = db.query('SELECT id,created_at,explanation FROM profile_changes WHERE company_id=? ORDER BY id DESC LIMIT 10', (cid,))
    return c

class ProfileInput(BaseModel):
    industry: str = Field(default='', max_length=150)
    business: str = Field(default='', max_length=2000)
    context: str = Field(default='', max_length=5000)
    keywords: list[str] = Field(default_factory=list, max_length=30)
    segments: list[str] = Field(default_factory=list, max_length=20)
    products: list[str] = Field(default_factory=list, max_length=20)

@app.patch('/api/companies/{cid}/profile')
def profile(cid: int, body: ProfileInput, tasks: BackgroundTasks):
    result = service.update_profile(cid, body.model_dump(exclude_unset=True))
    tasks.add_task(jobs.run, cid, 'discover')
    return result

@app.get('/api/companies/{cid}/interview')
def interview(cid: int):
    return {'next': service.next_question(cid), 'answers': db.query('SELECT * FROM answers WHERE company_id=? ORDER BY slot', (cid,))}

class AnswerInput(BaseModel):
    answer: str = Field(default='', max_length=5000)
    skipped: bool = False
    followup_answer: str | None = Field(default=None, max_length=5000)

@app.put('/api/companies/{cid}/interview/{slot}')
def answer(cid: int, slot: int, body: AnswerInput):
    if not 1 <= slot <= 10:
        raise ValueError('Question slot must be 1–10')
    return service.answer_question(cid, slot, **body.model_dump())

@app.get('/api/companies/{cid}/sources')
def sources(cid: int):
    return db.query("SELECT * FROM sources WHERE company_id=? AND status!='removed' ORDER BY category,status,id", (cid,))

@app.get('/api/companies/{cid}/competitors')
def competitor_profiles(cid: int):
    grouped = {}
    for s in db.query("SELECT * FROM sources WHERE company_id=? AND category='competitors' AND status!='removed'", (cid,)):
        name = s['competitor'] or urlsplit(s['url']).netloc
        profile = grouped.setdefault(name, {'name': name, 'status': 'Candidate overlap requires business review',
                                            'sources': [], 'observed_statements': []})
        profile['sources'].append({'id': s['id'], 'name': s['name'], 'url': s['url'], 'reason': s['reason'], 'health': s['health']})
        profile['observed_statements'].extend(db.query('SELECT id,title,snippet,url,published_at,discovered_at,verification FROM signals WHERE source_id=? ORDER BY discovered_at DESC LIMIT 5', (s['id'],)))
    return list(grouped.values())

class SourceInput(BaseModel):
    name: str = Field(min_length=2, max_length=250)
    url: str = Field(min_length=8, max_length=1500)
    category: Literal['customers', 'competitors', 'market']
    reason: str = Field(min_length=10, max_length=1000)
    competitor: str = Field(default='', max_length=150)
    reliability: int = Field(default=50, ge=0, le=100)

@app.post('/api/companies/{cid}/sources')
def source_add(cid: int, body: SourceInput):
    return {'id': service.add_source(cid, **body.model_dump())}

class SourceStatus(BaseModel):
    status: Literal['approved', 'pending', 'paused', 'removed']
    terms_reviewed: bool = False
    reliability: int | None = Field(default=None, ge=0, le=100)

@app.patch('/api/sources/{sid}')
def source_edit(sid: int, body: SourceStatus):
    service.approve_source(sid, body.status, body.terms_reviewed)
    if body.reliability is not None:
        db.execute('UPDATE sources SET reliability=? WHERE id=?', (body.reliability, sid))
    return {'ok': True}

@app.get('/api/sources/{sid}/history')
def source_history(sid: int):
    return db.query('SELECT * FROM crawls WHERE source_id=? ORDER BY id DESC LIMIT 100', (sid,))

@app.post('/api/sources/{sid}/crawl')
def source_crawl(sid: int, tasks: BackgroundTasks):
    tasks.add_task(service.crawl_source, sid)
    return {'queued': True}

@app.get('/api/companies/{cid}/signals')
def signals(cid: int, category: str = '', competitor: str = '', date_from: str = '', date_to: str = '',
            min_relevance: int = 0, min_impact: int = 0, verification: str = '', sort: str = 'date'):
    rows = reports.get_signals(cid)
    rows = [s for s in rows if (not category or s['category'] == category) and
            (not competitor or competitor.lower() in s['competitor'].lower()) and
            (not date_from or s['discovered_at'][:10] >= date_from) and
            (not date_to or s['discovered_at'][:10] <= date_to) and
            s['analysis']['strategic_relevance'] >= min_relevance and s['analysis']['impact'] >= min_impact and
            (not verification or s['verification'] == verification)]
    return sorted(rows, key=lambda x: x['score'] if sort == 'score' else x['discovered_at'], reverse=True)

class VerifyInput(BaseModel):
    verification: Literal['source_reported', 'internal_reported', 'reviewed', 'disputed']
    reviewer_note: str = Field(min_length=15, max_length=2000)

@app.patch('/api/signals/{sid}')
def signal_review(sid: int, body: VerifyInput):
    db.execute('UPDATE signals SET verification=?,reviewer_note=? WHERE id=?', (body.verification, body.reviewer_note, sid))
    return {'ok': True}

@app.post('/api/companies/{cid}/uploads')
async def import_file(cid: int, file: UploadFile):
    content = await file.read(config.MAX_UPLOAD + 1)
    return service.upload(cid, file.filename or 'upload', content)

@app.get('/api/uploads/{sid}')
def download_upload(sid: int):
    source = db.query("SELECT * FROM sources WHERE id=? AND category='internal'", (sid,), one=True)
    if not source:
        raise HTTPException(404)
    matches = list((config.DATA / 'uploads').glob(str(sid) + '.*'))
    if not matches:
        raise HTTPException(404)
    return FileResponse(matches[0], filename=source['name'])

@app.post('/api/companies/{cid}/jobs/{kind}')
def trigger(cid: int, kind: Literal['research', 'discover', 'monitor', 'weekly', 'monthly', 'brief'], tasks: BackgroundTasks):
    db.company(cid)
    if db.query("SELECT id FROM runs WHERE company_id=? AND status IN ('running','queued')", (cid,), one=True):
        raise HTTPException(409, 'A company job is already running. Check Activity for progress.')
    tasks.add_task(jobs.run, cid, kind)
    return {'queued': True}

@app.get('/api/companies/{cid}/runs')
def run_history(cid: int):
    return db.query('SELECT * FROM runs WHERE company_id=? ORDER BY id DESC LIMIT 100', (cid,))

@app.get('/api/companies/{cid}/briefs')
def briefs(cid: int):
    return db.query('SELECT * FROM briefs WHERE company_id=? ORDER BY id DESC', (cid,))

def rendered_report(md):
    return bleach.clean(markdown.markdown(html.escape(md), extensions=['tables']),
                        tags={'p','h1','h2','h3','ul','ol','li','strong','em','a','blockquote','code','pre','table','thead','tbody','th','tr','td','hr','br'},
                        attributes={'a':['href','title']}, protocols={'http','https'}, strip=True)

@app.get('/api/briefs/{bid}/export')
def export(bid: int, format: Literal['md', 'html', 'eml'] = 'md'):
    b = db.query('SELECT * FROM briefs WHERE id=?', (bid,), one=True)
    if not b:
        raise HTTPException(404)
    if format == 'html':
        body = '<!doctype html><html><meta charset="utf-8"><title>Monday Morning Brief</title><style>body{max-width:850px;margin:40px auto;padding:20px;font:16px/1.7 system-ui;color:#172a2a}h2{border-bottom:1px solid #ccc;padding-top:20px}a{color:#006e62}li{margin:12px 0}@media print{body{margin:0;max-width:none}}</style><body>' + rendered_report(b['markdown']) + '</body></html>'
        media = 'text/html'
    elif format == 'eml':
        from email.message import EmailMessage
        message = EmailMessage()
        message['Subject'] = 'Monday Morning Brief — ' + db.company(b['company_id'])['name']
        message.set_content(b['markdown'])
        body, media = message.as_bytes(), 'message/rfc822'
    else:
        body, media = b['markdown'], 'text/markdown'
    return Response(body, media_type=media, headers={'Content-Disposition': f'attachment; filename="brief-{bid}.{format}"'})

@app.get('/api/briefs/{bid}/view')
def brief_view(bid: int):
    b = db.query('SELECT * FROM briefs WHERE id=?', (bid,), one=True)
    if not b: raise HTTPException(404)
    return {'html': rendered_report(b['markdown'])}

@app.get('/api/companies/{cid}/actions')
def actions(cid: int):
    return db.query('SELECT * FROM actions WHERE company_id=? ORDER BY id DESC', (cid,))

class ActionInput(BaseModel):
    status: Literal['todo', 'in_progress', 'done']
    owner: str = Field(min_length=1, max_length=150)

@app.patch('/api/actions/{aid}')
def edit_action(aid: int, body: ActionInput):
    db.execute('UPDATE actions SET status=?,owner=? WHERE id=?', (body.status, body.owner, aid))
    return {'ok': True}

@app.get('/api/companies/{cid}/audits')
def audits(cid: int):
    return db.query('SELECT * FROM audits WHERE company_id=? ORDER BY id DESC', (cid,))

class SettingsInput(BaseModel):
    timezone: str
    brief_day: Literal['mon','tue','wed','thu','fri','sat','sun'] = 'mon'
    brief_time: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    monitor_hours: int = Field(ge=1, le=168)
    refresh_days: int = Field(ge=1, le=90)
    audit_day: int = Field(ge=1, le=28)
    enabled: bool

@app.put('/api/companies/{cid}/settings')
def settings(cid: int, body: SettingsInput):
    db.company(cid)
    try: ZoneInfo(body.timezone)
    except ZoneInfoNotFoundError: raise ValueError('Use an IANA time zone such as Asia/Kolkata')
    db.execute('UPDATE companies SET settings=? WHERE id=?', (db.dump(body.model_dump()), cid))
    jobs.configure(cid, reset=True)
    return {'ok': True}

@app.get('/api/companies/{cid}/schedules')
def schedules(cid: int):
    return db.query('SELECT * FROM schedules WHERE company_id=? ORDER BY next_run', (cid,))
