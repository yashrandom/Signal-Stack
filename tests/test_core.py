import io
from datetime import datetime, timedelta, timezone
import socket
import threading
import time
import pytest
from app import db, ai, web, service, reports, intelligence as intel, jobs, config

def record(text='Student visa admissions policy changes for university applicants.', title='Student visa update', url='https://example.org/update', published=None):
    return {'title':title,'url':url,'text':text,'published_at':published,'evidence_kind':'page_excerpt'}

@pytest.mark.parametrize('url',['http://127.0.0.1','http://169.254.169.254/latest/meta-data','http://[::1]/','http://localhost','file:///etc/passwd','https://user:pass@example.org','http://example.org:9999'])
def test_private_url_rejected(url):
    with pytest.raises(ValueError): web.public_url(url)

def test_dns_private_answer_rejected(monkeypatch):
    monkeypatch.setattr(socket,'getaddrinfo',lambda *args:[(None,None,None,None,('10.0.0.1',0))])
    with pytest.raises(ValueError): web.public_url('https://public-looking.example/')

def test_url_normalization():
    assert web.canonical('https://EXAMPLE.com/news?utm_source=x&b=2&a=1#top')=='https://example.com/news?a=1&b=2'

def test_confirmed_sector_takes_precedence_over_generic_software_words():
    p={'industry':'Commerce software','business':'Ecommerce software for stores with software developer tools','keywords':['software','developer']}
    assert intel.domain_context(p)['competitor']=='ecommerce store platform'

def test_robots_denial_and_redirect_check(monkeypatch):
    parser=web.RobotFileParser();parser.parse(['User-agent: *','Disallow: /private'])
    monkeypatch.setattr(web,'public_url',lambda u: web.canonical(u))
    monkeypatch.setattr(web,'robot_policy',lambda u:(parser,0))
    monkeypatch.setattr(web,'_get',lambda *args:(302,{'location':'/private'},b''))
    with pytest.raises(web.FetchError,match='Disallowed'): web.fetch('https://example.org/start')

def test_robots_unavailable_is_not_allow(monkeypatch):
    web._robots.clear()
    monkeypatch.setattr(web,'_get',lambda *args:(503,{},b''))
    with pytest.raises(web.FetchError,match='permission'): web.robot_policy('https://example.org/news')

def test_feed_dates_and_metadata():
    doc={'url':'https://example.org/feed','text':'<rss version="2.0"><channel><title>News</title><item><title>Visa update</title><link>https://example.org/visa</link><description>Student application requirements changed.</description><pubDate>Mon, 01 Jun 2020 10:00:00 GMT</pubDate></item></channel></rss>'}
    parsed=web.parse_document(doc)
    assert parsed['records'][0]['published_at'].startswith('2020-06-01')
    assert parsed['records'][0]['evidence_kind']=='feed_excerpt'
    assert web.date_iso('2099-01-01') is None

def test_dedup_history_and_changes(source):
    cid=source['company_id']
    assert service.ingest_record(cid,source,record())
    assert not service.ingest_record(cid,source,record())
    assert service.ingest_record(cid,source,record(text='Changed student visa requirements and university application deadlines.'))
    rows=db.query('SELECT * FROM signals WHERE company_id=? ORDER BY id',(cid,))
    assert [r['event_type'] for r in rows]==['baseline_observation','changed_content']
    assert rows[0]['duplicate_count']==1
    assert not service.ingest_record(cid,source,record(url='https://other.example/update',text='Syndicated copy'))
    assert len(db.query('SELECT * FROM signals'))==2

def test_crawler_persists_actual_records_and_failure(source,monkeypatch):
    monkeypatch.setattr(web,'fetch',lambda u:{'url':u,'text':'<html><title>News</title><main>'+('Students university admissions visa. '*8)+'</main></html>'})
    first=service.crawl_source(source['id'])
    second=service.crawl_source(source['id'])
    assert first['new_records']==1 and second['duplicates']==1
    def fail(url): raise web.FetchError('Disallowed by robots.txt')
    monkeypatch.setattr(web,'fetch',fail)
    assert service.crawl_source(source['id'])['status']=='failed'
    assert db.query('SELECT count(*) n FROM crawls',one=True)['n']==3
    assert db.query('SELECT health FROM sources',one=True)['health']=='failed'

def test_unapproved_sources_never_collected(company):
    cid=company();sid=service.add_source(cid,'Feed','https://example.net/rss','market','Monitor industry news')
    with pytest.raises(ValueError):service.approve_source(sid,'approved',False)
    with pytest.raises(ValueError):service.crawl_source(sid)

def test_adaptive_interview_skip_edit_followup(company):
    c1=company('StudyCo')
    c2=company('CartCo','Commerce software','ecommerce store merchants',['merchant','checkout'])
    q1=service.next_question(c1);q2=service.next_question(c2)
    assert q1['question']!=q2['question']
    questions=[]
    for i in range(1,11):
        q=service.next_question(c1);assert q['slot']==i;questions.append(q['question'])
        service.answer_question(c1,i,'Scholarship and visa delays for Indian students',skipped=i==9)
    assert service.next_question(c1)['complete']
    assert len(set(questions))==10
    service.answer_question(c1,1,'University counselling revenue')
    service.answer_question(c1,1,'',followup_answer='Priority is conversion')
    p=db.company(c1)['profile']['interview']
    assert p['internal']['skipped'] is True
    assert p['revenue']['followup_answer']=='Priority is conversion'

def test_ranking_separates_evidence_relevance_and_recency(source):
    a,score=intel.analyse(db.company(source['company_id']),source,record(published='2020-01-01T00:00:00+00:00'),'published_item')
    assert a['factors']['recency']<5
    assert a['source_reliability']==85
    assert a['evidence_strength']!=a['source_reliability']
    assert 0<=score<=100 and 'confidence' not in a

def test_brief_does_not_relabel_old_baseline_as_news(source):
    cid=source['company_id']
    service.ingest_record(cid,source,record(title='Old policy',published='2020-01-01T00:00:00+00:00'))
    service.ingest_record(cid,source,record(title='Undated page',url='https://example.org/undated'))
    result=reports.build(cid)
    b=db.query('SELECT * FROM briefs WHERE id=?',(result['brief_id'],),one=True)
    summary=b['markdown'].split('## Executive Summary')[1].split('## Customer Signals')[0]
    assert 'No meaningful recent developments' in summary
    assert 'Old policy' not in summary
    assert 'Unknown; never inferred' in b['markdown']
    assert 'target of three is unmet' in b['markdown']
    assert 'No internal files supplied' in b['markdown']

def test_current_evidence_actions_and_citations(source):
    r=record(text='A new university scholarship funding opportunity for international student admissions.',published=db.now())
    service.ingest_record(source['company_id'],source,r)
    result=reports.build(source['company_id'])
    assert result['meaningful_records']==1
    assert db.query('SELECT count(*) n FROM actions',one=True)['n']==1
    text=db.query('SELECT markdown FROM briefs',one=True)['markdown']
    assert 'https://example.org/update' in text and '[S1]' in text

def test_context_changes_rescore_and_preserve_briefs(source):
    cid=source['company_id'];service.ingest_record(cid,source,record(published=db.now()));reports.build(cid)
    before=db.query('SELECT markdown FROM briefs',one=True)['markdown']
    result=service.update_profile(cid,{'keywords':['battery','charging'],'context':'electric mobility'})
    assert result['source_reassessment']
    assert db.query('SELECT markdown FROM briefs',one=True)['markdown']==before
    assert db.unpack(db.query('SELECT analysis FROM signals',one=True)['analysis'])['context_changed']

def test_csv_text_excel_pdf_imports():
    assert 'row-2'==service.parse_upload('data.csv',b'issue,status\nvisa delay,lost\n')[0][0]
    assert len(service.parse_upload('notes.txt',b'one paragraph\n\nanother paragraph'))==2
    from openpyxl import Workbook
    wb=Workbook();ws=wb.active;ws.append(['issue','status']);ws.append(['fees','lost']);bio=io.BytesIO();wb.save(bio)
    assert 'fees' in service.parse_upload('data.xlsx',bio.getvalue())[0][1]
    from reportlab.pdfgen.canvas import Canvas
    bio=io.BytesIO();canvas=Canvas(bio);canvas.drawString(30,700,'Customer requests faster support.');canvas.save()
    assert 'faster support' in service.parse_upload('notes.pdf',bio.getvalue())[0][1]

def test_internal_upload_duplicate_and_private_provenance(company):
    cid=company();content=b'issue,status\nvisa delay,lost\napplication fees,objection\n'
    first=service.upload(cid,'feedback.csv',content);second=service.upload(cid,'feedback.csv',content)
    assert first['imported']==2 and second['duplicates']==2
    row=db.query('SELECT * FROM signals',one=True)
    assert row['verification']=='internal_reported' and row['url'].startswith('/api/uploads/')
    assert service.upload(cid,'renamed.csv',content)['imported']==0

def test_discovery_varies_without_company_lists(company,monkeypatch):
    calls=[]
    def search(q,n):
        calls.append(q)
        return [{'url':'https://candidate.example/','title':'Candidate official website','snippet':'A provider for this customer job','query':q}]
    monkeypatch.setattr(web,'search',search)
    cid=company();service.discover(cid);first=calls.copy();calls.clear()
    cid2=company('EnergyCo','Energy and transport','electric vehicle charging',['electric','battery']);service.discover(cid2)
    assert first!=calls
    assert all(s['status']=='pending' for s in db.query('SELECT * FROM sources'))

def test_job_failure_is_visible(company,monkeypatch):
    def fail(cid):raise RuntimeError('Simulated upstream failure')
    monkeypatch.setattr(service,'research',fail)
    rid=jobs.run(company(),'research')
    run=db.query('SELECT * FROM runs WHERE id=?',(rid,),one=True)
    assert run['status']=='failed' and 'Simulated' in run['detail'] and run['finished_at']

def test_weekly_saves_brief_and_exposes_failed_collection(source,monkeypatch):
    cid=source['company_id']
    service.ingest_record(cid,source,record(published=db.now()))
    calls=[]
    def monitor(company_id):
        calls.append(company_id)
        return {'sources':1,'failed':1,'success':0,'new_records':0,'results':[]}
    monkeypatch.setattr(service,'monitor',monitor)
    rid=jobs.run(cid,'weekly')
    run=db.query('SELECT * FROM runs WHERE id=?',(rid,),one=True)
    assert calls==[cid] and run['status']=='failed'
    assert db.unpack(run['detail'])['brief_id']
    assert len(db.query('SELECT * FROM briefs'))==1

def test_monthly_audit_proposes_changes_without_approving(source,monkeypatch):
    monkeypatch.setattr(web,'fetch',lambda u:{'text':'readable response','url':u})
    def discover(cid):
        sid=service.add_source(cid,'New candidate','https://new.example/','market','Test candidate for source review')
        return {'proposed':1,'source_ids':[sid],'errors':[]}
    monkeypatch.setattr(service,'discover',discover)
    report=service.audit(source['company_id'])
    assert report['sources'][0]['health']=='healthy'
    assert report['discovery']['proposed']==1
    candidate=db.query("SELECT * FROM sources WHERE url='https://new.example/'",one=True)
    assert candidate['status']=='pending'
    assert db.query('SELECT count(*) n FROM audits',one=True)['n']==1

def test_weekly_and_monthly_timezone_and_restart(company):
    cid=company();s=db.company(cid)['settings']
    fixed=datetime(2026,12,5,12,tzinfo=timezone.utc)
    assert jobs.next_due(s,'weekly',fixed)=='2026-12-07T03:30:00+00:00'
    assert jobs.next_due(s,'monthly',fixed)=='2027-01-01T03:30:00+00:00'
    jobs.configure(cid);db.execute("UPDATE schedules SET next_run='2020-01-01T00:00:00+00:00' WHERE company_id=? AND kind='weekly'",(cid,));jobs.configure(cid)
    assert db.query("SELECT next_run FROM schedules WHERE kind='weekly'",one=True)['next_run'].startswith('2020')

def test_persistent_due_scheduler_dispatch(company,monkeypatch):
    cid=company();jobs.configure(cid);called=[]
    db.execute("UPDATE schedules SET next_run='2020-01-01T00:00:00+00:00' WHERE company_id=? AND kind='weekly'",(cid,))
    monkeypatch.setattr(jobs.scheduler,'add_job',lambda fn,**kw:called.append(kw['args']))
    jobs.tick();jobs.tick()
    assert called==[[cid,'weekly']]

def test_real_scheduler_executes_callback():
    from apscheduler.schedulers.background import BackgroundScheduler
    event=threading.Event();s=BackgroundScheduler(timezone='UTC')
    s.add_job(event.set,'date',run_date=datetime.now(timezone.utc)+timedelta(milliseconds=150))
    s.start()
    try: assert event.wait(3)
    finally:s.shutdown()

def test_http_endpoints_and_html_sanitization(company,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app,rendered_report
    monkeypatch.setattr(jobs,'start',lambda:None);monkeypatch.setattr(jobs,'stop',lambda:None)
    cid=company()
    with TestClient(app) as client:
        assert client.get('/').status_code==200
        assert client.get('/api/companies').json()[0]['id']==cid
        assert client.get(f'/api/companies/{cid}/interview').json()['next']['slot']==1
        assert client.post(f'/api/companies/{cid}/uploads',files={'file':('notes.txt',b'Customer reports expensive fees.','text/plain')}).status_code==200
        assert client.get(f'/api/companies/{cid}/signals').json()[0]['category']=='internal'
        assert client.post(f'/api/companies/{cid}/jobs/brief').status_code==200
        b=client.get(f'/api/companies/{cid}/briefs').json()[0]
        for fmt in ['md','html','eml']:
            r=client.get(f'/api/briefs/{b["id"]}/export?format={fmt}');assert r.status_code==200
        assert client.post(f'/api/companies/{cid}/jobs/brief',headers={'Origin':'https://evil.example'}).status_code==403
    result=rendered_report('<script>alert(1)</script> [bad](javascript:alert(1))')
    assert '<script>' not in result and 'href="javascript' not in result
