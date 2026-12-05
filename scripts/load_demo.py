"""Install the included real collection snapshot into an EMPTY local workspace."""
from pathlib import Path
import shutil
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config, db, jobs

source = config.ROOT / 'demo' / 'signal_stack_demo.sqlite3'
if not source.exists():
    raise SystemExit('No snapshot supplied. Use the UI to research and collect real sources.')
if config.DB_PATH.exists():
    db.init()
    if db.query('SELECT id FROM companies LIMIT 1'):
        raise SystemExit('Workspace already has companies; refusing to overwrite. Set SIGNAL_DATA_DIR to a new directory, then retry.')
shutil.copyfile(source, config.DB_PATH)
db.init()
# The snapshot must never trigger a backlog of old scheduled crawls immediately.
db.execute('DELETE FROM schedules')
for company in db.query('SELECT id FROM companies'):
    jobs.configure(company['id'], reset=True)
print('Loaded observed public-source data. Demo interview answers are labelled assumptions. Open the app.')
