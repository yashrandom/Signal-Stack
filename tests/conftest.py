import pytest
from app import db, config, ai, web

@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'test.sqlite3')
    monkeypatch.setattr(config, 'DATA', tmp_path)
    monkeypatch.setattr(ai, 'ask', lambda *args, **kwargs: None)
    monkeypatch.setattr(ai, 'health', lambda *args, **kwargs: {'available': False, 'model': 'test', 'detail': 'Test rules mode'})
    db.init()

@pytest.fixture
def company():
    def make(name='Acme', industry='International education', context='student admissions', keywords=None):
        return db.execute('INSERT INTO companies(name,website,profile,settings,created_at,updated_at) VALUES(?,?,?,?,?,?)',
            (name, 'https://example.com/', db.dump({'industry':industry,'business':context,'context':context,
                'keywords':keywords or ['student','visa','admissions','university']}),
             db.dump({'timezone':'Asia/Kolkata','brief_day':'mon','brief_time':'09:00','monitor_hours':24,'refresh_days':7,'audit_day':1,'enabled':True}),db.now(),db.now()))
    return make

@pytest.fixture
def source(company):
    from app import service
    cid=company()
    sid=service.add_source(cid,'Official education updates','https://example.org/news','market','Monitor student visa and university admissions rules',reliability=85)
    service.approve_source(sid,'approved',True)
    return db.query('SELECT * FROM sources WHERE id=?',(sid,),one=True)
