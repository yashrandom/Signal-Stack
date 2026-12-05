"""One local scheduler process; due times and failure history survive restarts."""
import json
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from . import db, service, reports

_locks = {}
_guard = threading.Lock()
scheduler = BackgroundScheduler(timezone='UTC')
KINDS = ('weekly', 'monthly', 'monitor', 'refresh')

def next_due(settings, kind, current=None):
    current = current or datetime.now(timezone.utc)
    zone = ZoneInfo(settings['timezone'])
    hour, minute = map(int, settings['brief_time'].split(':'))
    if kind == 'weekly':
        trigger = CronTrigger(day_of_week=settings['brief_day'], hour=hour, minute=minute, timezone=zone)
    elif kind == 'monthly':
        trigger = CronTrigger(day=settings['audit_day'], hour=hour, minute=minute, timezone=zone)
    else:
        return (current + (timedelta(hours=settings['monitor_hours']) if kind == 'monitor' else timedelta(days=settings['refresh_days']))).isoformat(timespec='seconds')
    return trigger.get_next_fire_time(None, current + timedelta(seconds=1)).astimezone(timezone.utc).isoformat(timespec='seconds')

def configure(cid, reset=False):
    settings = db.company(cid)['settings']
    if not settings.get('enabled', True):
        db.execute('DELETE FROM schedules WHERE company_id=?', (cid,))
        return
    for kind in KINDS:
        sql = 'INSERT OR REPLACE' if reset else 'INSERT OR IGNORE'
        db.execute(sql + ' INTO schedules(company_id,kind,next_run) VALUES(?,?,?)', (cid, kind, next_due(settings, kind)))

def run(cid, kind):
    with _guard:
        lock = _locks.setdefault(cid, threading.Lock())
    rid = db.execute('INSERT INTO runs(company_id,kind,started_at,status) VALUES(?,?,?,?)', (cid, kind, db.now(), 'queued'))
    with lock:
        db.execute("UPDATE runs SET status='running' WHERE id=?", (rid,))
        status = 'success'
        try:
            if kind == 'research': result = service.research(cid)
            elif kind in ('discover', 'refresh'): result = service.discover(cid)
            elif kind == 'monitor': result = service.monitor(cid)
            elif kind == 'monthly': result = service.audit(cid)
            elif kind in ('weekly', 'brief'):
                collected = service.monitor(cid) if kind == 'weekly' else None
                result = {'collection': collected, **reports.build(cid)}
                if collected and collected['failed']:
                    status = 'partial' if collected['success'] else 'failed'
            else: raise ValueError('Unknown job type')
            if kind == 'monitor' and result['failed']:
                status = 'partial' if result['success'] else 'failed'
            if kind in ('discover', 'refresh') and result['errors']:
                status = 'partial' if result['proposed'] else 'failed'
            if kind == 'monthly' and (result['discovery']['errors'] or any(x['health'] == 'failed' for x in result['sources'])):
                status = 'partial'
            detail = db.dump(result)
        except Exception as exc:
            status, detail = 'failed', f'{type(exc).__name__}: {exc}'[:2000]
        db.execute('UPDATE runs SET finished_at=?,status=?,detail=? WHERE id=?', (db.now(), status, detail, rid))
    return rid

def tick():
    current = db.now()
    for schedule in db.query('SELECT * FROM schedules WHERE next_run<=? ORDER BY next_run', (current,)):
        cid, kind = schedule['company_id'], schedule['kind']
        # Busy companies retain their due time, rather than silently dropping the job.
        if db.query("SELECT id FROM runs WHERE company_id=? AND status IN ('running','queued')", (cid,), one=True):
            continue
        settings = db.company(cid)['settings']
        due = next_due(settings, kind)
        with db.connection() as con:
            claimed = con.execute('UPDATE schedules SET next_run=? WHERE company_id=? AND kind=? AND next_run=?',
                                  (due, cid, kind, schedule['next_run'])).rowcount
        if claimed:
            scheduler.add_job(run, args=[cid, kind], misfire_grace_time=3600)

def start():
    db.execute("UPDATE runs SET status='failed',finished_at=?,detail='Interrupted by application restart; rerun manually' WHERE status IN ('running','queued')", (db.now(),))
    for c in db.query('SELECT id FROM companies'):
        configure(c['id'])
    scheduler.add_job(tick, 'interval', seconds=15, id='dispatch', replace_existing=True, max_instances=1, coalesce=True)
    scheduler.start()

def stop():
    if scheduler.running:
        scheduler.shutdown(wait=False)
