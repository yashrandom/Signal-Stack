"""Optional single-shot CLI. Do not run concurrently with another scheduler process."""
from pathlib import Path
import argparse
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, jobs

parser=argparse.ArgumentParser()
parser.add_argument('company_id',type=int)
parser.add_argument('kind',choices=['research','discover','monitor','weekly','monthly','brief'])
args=parser.parse_args()
db.init()
rid=jobs.run(args.company_id,args.kind)
print(db.query('SELECT * FROM runs WHERE id=?',(rid,),one=True))
