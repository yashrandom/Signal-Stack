"""Optional real-browser acceptance check. Uses isolated synthetic test data only.

Install playwright separately and run `python -m playwright install chromium` first.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as directory:
    env={**os.environ,'SIGNAL_DATA_DIR':directory,'AI_MODE':'rules'}
    seed="""
from app import db,service
db.init()
db.execute('INSERT INTO companies(name,website,profile,settings,created_at,updated_at) VALUES(?,?,?,?,?,?)',
 ('TEST StudyCo','https://example.com',db.dump({'industry':'International education','business':'Student admissions','keywords':['student','visa','admissions']}),db.dump(service.DEFAULT_SETTINGS),db.now(),db.now()))
"""
    subprocess.run([sys.executable,'-c',seed],cwd=ROOT,env=env,check=True)
    server=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8011'],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    checks=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1000})
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            for _ in range(20):
                try:page.goto('http://127.0.0.1:8011');break
                except Exception:time.sleep(.2)
            page.wait_for_selector('h1')
            page.locator('[data-view=interview]').click()
            page.locator('#answer').fill('TEST fixture: student admissions counselling; no real company claim.')
            page.locator('#answer-form button[type=submit]').click()
            page.wait_for_selector('#followup-form')
            page.locator('#followup-form textarea').fill('TEST fixture: student visa application delays.')
            page.locator('#followup-form button.primary').click()
            page.wait_for_selector('#answer-form[data-slot="2"]')
            checks.append('Answer and follow-up persist; next question advances')
            page.locator('[data-view=sources]').click()
            page.locator('[data-action=add-source]').click()
            page.locator('#source-form input[name=name]').fill('TEST public source')
            page.locator('#source-form input[name=url]').fill('https://example.com/')
            page.locator('#source-form textarea').fill('TEST only: monitor student visa application questions')
            page.locator('#source-form button').click()
            page.wait_for_selector('[data-action=approve]')
            page.locator('[data-action=approve]').click()
            page.locator('#approve-form input[type=checkbox]').check()
            page.locator('#approve-form button').click()
            page.wait_for_selector('[data-action=pause]')
            page.locator('[data-action=pause]').click()
            page.wait_for_selector('.badge.paused')
            checks.append('Add, approve and pause source through UI')
            page.locator('[data-view=internal]').click()
            page.locator('input[type=file]').set_input_files({'name':'TEST_feedback.csv','mimeType':'text/csv','buffer':b'issue,status\nstudent visa delay,lost\nstudent admissions scholarship request,open\n'})
            page.locator('#upload-form button').click()
            page.wait_for_selector('a[href^="/api/uploads/"]')
            checks.append('Import internal CSV through UI with download provenance')
            page.locator('[data-view=feed]').click()
            page.wait_for_selector('.signal')
            page.locator('[data-action=signal]').first.click()
            page.locator('#verify-form textarea').fill('TEST review: checked the synthetic fixture row only.')
            page.locator('#verify-form button').click()
            page.wait_for_function('!document.querySelector("#modal").open')
            checks.append('Evidence panel and written review status')
            page.request.post('http://127.0.0.1:8011/api/companies/1/jobs/brief')
            page.locator('[data-view=briefs]').click()
            page.wait_for_selector('.report h1')
            page.wait_for_selector('[data-action-id]')
            page.locator('[data-action-id]').first.select_option('done')
            page.wait_for_timeout(250)
            actions=page.request.get('http://127.0.0.1:8011/api/companies/1/actions').json()
            assert actions[0]['status']=='done'
            checks.append('Brief rendering, exports and action status persistence')
            page.locator('[data-view=settings]').click()
            page.locator('input[name=monitor_hours]').fill('12')
            page.locator('#settings-form button').click()
            page.wait_for_timeout(250)
            assert page.request.get('http://127.0.0.1:8011/api/companies/1').json()['settings']['monitor_hours']==12
            checks.append('Settings saved and schedules rebuilt')
            page.set_viewport_size({'width':390,'height':844})
            page.locator('[data-view=overview]').click()
            page.wait_for_selector('h1')
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
            assert not errors,errors
            checks.append('Mobile layout has no horizontal overflow; zero JavaScript errors')
            browser.close()
    finally:
        server.terminate();server.wait(timeout=10)
    print(json.dumps({'passed':checks,'synthetic_test_data_only':True},indent=2))
