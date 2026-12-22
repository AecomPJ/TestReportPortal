#!/usr/bin/env python3
"""Run against a running stack. Adds isolated smoke apps; never deletes user data."""
import base64
import csv
import http.cookiejar
import io
import re
import json
import os
import unittest
import urllib.parse
import urllib.request
import urllib.error
import uuid
BASE = os.environ.get('LEDGER_URL', 'http://127.0.0.1:3000') + '/api'
LOGIN_ID = os.environ.get('LEDGER_LOGIN_ID', '')
PASSWORD = os.environ.get('LEDGER_PASSWORD', '')
ACTOR = ''
def new_session(): return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def setUpModule():
    """Log in as an administrator; every urlopen below then sends the session cookie."""
    global ACTOR
    if not LOGIN_ID or not PASSWORD: raise SystemExit('LEDGER_LOGIN_ID と LEDGER_PASSWORD に管理者のIDとパスワードを設定してください')
    urllib.request.install_opener(new_session())
    ACTOR=call('/login','POST',{'login_id':LOGIN_ID,'password':PASSWORD})['display_name']
def raw_call(opener, path, method='GET', body=None, headers=None):
    """Return (status, body bytes, headers) for a given session, without raising on HTTP errors."""
    req=urllib.request.Request(BASE+path,method=method,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json',**(headers or {})})
    try:
        with opener.open(req,timeout=15) as r: return r.status,r.read(),r.headers
    except urllib.error.HTTPError as e: return e.code,e.read(),e.headers
def call(path, method='GET', body=None, expected=200):
    req = urllib.request.Request(BASE+path, method=method, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=15) as r:
            assert r.status == expected, (r.status,expected)
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code != expected: raise AssertionError((e.code,e.read().decode())) from e
        return json.load(e)
class Workflow(unittest.TestCase):
    def test_ledger(self):
        self.assertEqual(call('/health')['status'],'ok')
        req=urllib.request.Request(BASE+'/apps',data=b'{"name":"forbidden"}',headers={'Content-Type':'application/json','Origin':'https://other.example'})
        with self.assertRaises(urllib.error.HTTPError) as caught: urllib.request.urlopen(req)
        self.assertEqual(caught.exception.code,403)
        app=call('/apps','POST',{'name':'Smoke '+uuid.uuid4().hex[:8]},201)
        path=f"/apps/{app['id']}"
        renamed=call(path,'PUT',{'name':' Renamed ','package_name':'com.example.smoke','description':'更新後'})
        self.assertEqual((renamed['id'],renamed['name'],renamed['package_name'],renamed['description']),(app['id'],'Renamed','com.example.smoke','更新後'))
        self.assertNotIn('current_version',renamed)
        call(path,'PUT',{'name':'x','current_version':'1.0.0'},400)
        call(path,'PUT',{'name':' '},400)
        call(path,'PUT',{'name':'x','unknown':1},400)
        call('/apps/999999999','PUT',{'name':'x'},404)
        definition=dict(case_key='LOGIN-001',title='ログイン',category='認証',precondition='',steps='ログインを押す',expected_result='ホーム画面',test_type='both',sort_order=0,is_active=True)
        case=call(path+'/cases','POST',definition,201); cid=case['id']
        call(path+'/cases','POST',definition,409)
        call(path+'/cases','POST',{**definition,'unknown':True},400)
        call(path+'/runs','POST',{'run_type':'manual','case_ids':[cid,cid]},400)
        other=call('/apps','POST',{'name':'Other '+uuid.uuid4().hex[:8]},201)
        call(f"/apps/{other['id']}/runs",'POST',{'run_type':'manual','case_ids':[cid]},400)
        first=call(path+'/runs','POST',dict(run_type='manual',case_ids=[cid],started_at='2026-01-01T00:00:00Z'),201)
        detail=lambda:call(f"/runs/{first['id']}")
        rid=detail()['results'][0]['id']
        call(f'/results/{rid}','PUT',{'status':'invalid'},400)
        call(f'/results/{rid}','PUT',{'status':'failed','comment':'接続エラー'})
        h=call(f'/results/{rid}/history')[0]
        self.assertEqual(h['before_data']['status'],'not_run')
        self.assertEqual(h['after_data']['status'],'failed')
        call(f'/results/{rid}','PUT',{'status':'passed'})
        call(f"/results/{rid}/restore/{h['id']}",'POST',{'reason':'誤編集の復元'})
        self.assertEqual(detail()['results'][0]['status'],'failed')
        self.assertEqual(call(f'/results/{rid}/history')[0]['action'],'restored')
        call(f'/cases/{cid}','PUT',{**definition,'title':'変更後のケース'})
        self.assertEqual(detail()['results'][0]['case_snapshot']['title'],'ログイン')
        second=call(path+'/runs','POST',dict(run_type='automated',runner_name='Maestro',case_ids=[cid],started_at='2026-01-02T00:00:00Z'),201)
        r2=call(f"/runs/{second['id']}")['results'][0]
        call(f"/results/{r2['id']}",'PUT',{'status':'passed'})
        call(f"/results/{r2['id']}/restore/{h['id']}",'POST',{},404)
        self.assertEqual([r['status'] for r in call(path+'/cases')[0]['recent_results']],['passed','failed'])
        self.assertEqual(len(call(f'/cases/{cid}/results')),2)
        image=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1sAAAAASUVORK5CYII=')
        raw=b'--ledger\r\nContent-Disposition: form-data; name="file"; filename="screen.png"\r\nContent-Type: image/png\r\n\r\n'+image+b'\r\n--ledger--\r\n'
        req=urllib.request.Request(BASE+f'/results/{rid}/attachments',data=raw,headers={'Content-Type':'multipart/form-data; boundary=ledger'})
        with urllib.request.urlopen(req) as res:
            self.assertEqual(res.status,201); attachment=json.load(res)
        self.assertNotIn('storage_path',attachment)
        with urllib.request.urlopen(BASE+f"/attachments/{attachment['id']}") as res:
            self.assertEqual(res.read(),image)
        call(f'/cases/{cid}','PUT',{**definition,'is_active':False})
        call(path+'/runs','POST',dict(run_type='manual',case_ids=[cid]),400)
        self.assertEqual(len(call(path+'/runs')),2)
        self.assertEqual(call(f'/cases/{cid}/history')[0]['action'],'deactivated')
        print(f"Validated app={app['id']}, case={cid}, runs={first['id']},{second['id']}")
class CaseByKey(unittest.TestCase):
    def test_case_by_key(self):
        app=call('/apps','POST',{'name':'Smoke '+uuid.uuid4().hex[:8]},201)
        other=call('/apps','POST',{'name':'Other '+uuid.uuid4().hex[:8]},201)
        key='SYNC/001'; enc=urllib.parse.quote(key,safe='')
        path=f"/apps/{app['id']}/cases/by-key/{enc}"
        definition=dict(title='同期ケース',steps='開く',expected_result='表示',test_type='automated',changed_by='sync')
        call(path,expected=404)
        created=call(path,'PUT',definition,201)
        self.assertEqual(created['case_key'],key)
        self.assertEqual(call(path)['id'],created['id'])
        call(path,'PUT',definition)  # unchanged: no new history
        updated=call(path,'PUT',{**definition,'title':'同期ケース改'})
        self.assertEqual(updated['id'],created['id'])
        self.assertEqual([h['action'] for h in call(f"/cases/{created['id']}/history")],['updated','created'])
        call(path,'PUT',{**definition,'case_key':'OTHER'},400)
        call(path,'PUT',{**definition,'test_type':'invalid'},400)
        call(f"/apps/{other['id']}/cases/by-key/{enc}",expected=404)
        call(f"/apps/{other['id']}/cases/by-key/{enc}",'PUT',definition,201)
        self.assertEqual(call(path)['title'],'同期ケース改')
        call('/apps/999999999/cases/by-key/X',expected=404)
        # Surrounding whitespace and percent signs are part of the key and must not be trimmed or double-decoded.
        for raw in (' SPACED ','PCT%41'):
            p=f"/apps/{app['id']}/cases/by-key/"+urllib.parse.quote(raw,safe='')
            self.assertEqual(call(p,'PUT',definition,201)['case_key'],raw)
            self.assertEqual(call(p)['case_key'],raw)
        call(f"/apps/{app['id']}/cases/by-key/SPACED",expected=404)
class UpdateRun(unittest.TestCase):
    def test_update_run(self):
        app=call('/apps','POST',{'name':'Smoke '+uuid.uuid4().hex[:8]},201)
        case=call(f"/apps/{app['id']}/cases",'POST',dict(case_key='RUN-001',title='実行',steps='開く',expected_result='表示',test_type='automated'),201)
        run=call(f"/apps/{app['id']}/runs",'POST',dict(run_type='automated',case_ids=[case['id']],device_name='Pixel',started_at='2026-01-01T00:00:00Z'),201)
        self.assertIsNone(run['finished_at'])
        rpath=f"/runs/{run['id']}"
        call(rpath,'PATCH',{'finished_at':'2025-12-31T23:59:59Z'},400)
        call(rpath,'PATCH',{},400)
        call(rpath,'PATCH',{'unknown':1},400)
        call('/runs/999999999','PATCH',{'notes':'x'},404)
        updated=call(rpath,'PATCH',{'finished_at':'2026-01-01T00:30:00Z','summary':'完了'})
        self.assertTrue(updated['finished_at'].startswith('2026-01-01T00:30:00'))
        self.assertEqual(updated['device_name'],'Pixel')
        self.assertEqual(call(rpath)['summary'],'完了')
class ResultByKey(unittest.TestCase):
    def test_result_by_key(self):
        app=call('/apps','POST',{'name':'Smoke '+uuid.uuid4().hex[:8]},201)
        path=f"/apps/{app['id']}"
        base=dict(title='キー',steps='開く',expected_result='表示',test_type='automated')
        a=call(path+'/cases','POST',{**base,'case_key':'KEY/001'},201)
        b=call(path+'/cases','POST',{**base,'case_key':'KEY-002'},201)
        run=call(path+'/runs','POST',dict(run_type='automated',case_ids=[a['id']]),201)
        rpath=f"/runs/{run['id']}/results/by-key/"+urllib.parse.quote('KEY/001',safe='')
        call(f"/runs/{run['id']}/results/by-key/KEY-002",'PATCH',{'status':'passed'},404)
        call(f"/runs/999999999/results/by-key/KEY-002",'PATCH',{'status':'passed'},404)
        call(rpath,'PATCH',{},400)
        call(rpath,'PATCH',{'status':'invalid'},400)
        call(rpath,'PUT',{'status':'failed','actual_result':'エラー','comment':'初回','changed_by':'CI'})
        patched=call(rpath,'PATCH',{'comment':'再確認'})
        self.assertEqual((patched['status'],patched['actual_result'],patched['comment']),('failed','エラー','再確認'))
        history=call(f"/results/{patched['id']}/history")
        self.assertEqual([h['action'] for h in history],['updated','updated','created'])
        image=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1sAAAAASUVORK5CYII=')
        raw=b'--ledger\r\nContent-Disposition: form-data; name="file"; filename="screen.png"\r\nContent-Type: image/png\r\n\r\n'+image+b'\r\n--ledger--\r\n'
        req=urllib.request.Request(BASE+rpath+'/attachments',data=raw,headers={'Content-Type':'multipart/form-data; boundary=ledger'})
        with urllib.request.urlopen(req) as res: self.assertEqual(res.status,201)
        self.assertEqual(len(call(f"/runs/{run['id']}")['results'][0]['attachments']),1)
        # A key with surrounding whitespace is distinct from the trimmed key and must address its own result.
        spaced=call(path+'/cases','POST',{**base,'case_key':' KEY-002 '},201)
        run2=call(path+'/runs','POST',dict(run_type='automated',case_ids=[b['id'],spaced['id']]),201)
        r=call(f"/runs/{run2['id']}/results/by-key/"+urllib.parse.quote(' KEY-002 ',safe=''),'PATCH',{'status':'blocked'})
        self.assertEqual(r['test_case_id'],spaced['id'])
        self.assertEqual(call(f"/runs/{run2['id']}/results/by-key/KEY-002",'PATCH',{'status':'passed'})['test_case_id'],b['id'])
def send(path, data, headers, expected):
    req=urllib.request.Request(BASE+path,method='POST',data=data,headers=headers)
    try:
        with urllib.request.urlopen(req,timeout=15) as r:
            assert r.status==expected,(r.status,expected)
            return json.load(r),r.headers
    except urllib.error.HTTPError as e:
        if e.code!=expected: raise AssertionError((e.code,e.read().decode())) from e
        return json.load(e),e.headers
class Idempotency(unittest.TestCase):
    def test_idempotency_key(self):
        app=call('/apps','POST',{'name':'Smoke '+uuid.uuid4().hex[:8]},201)
        path=f"/apps/{app['id']}"
        case=call(path+'/cases','POST',dict(case_key='IDEM-001',title='冪等',steps='開く',expected_result='表示',test_type='automated'),201)
        key=uuid.uuid4().hex
        body=json.dumps(dict(run_type='automated',case_ids=[case['id']])).encode()
        h={'Content-Type':'application/json','Idempotency-Key':key}
        first,_=send(path+'/runs',body,h,201)
        again,headers=send(path+'/runs',body,h,201)
        self.assertEqual(first['id'],again['id'])
        self.assertEqual(headers.get('Idempotent-Replayed'),'true')
        send(path+'/runs',json.dumps(dict(run_type='manual',case_ids=[case['id']])).encode(),h,409)
        self.assertEqual(len(call(path+'/runs')),1)
        failed=dict(h,**{'Idempotency-Key':uuid.uuid4().hex})
        send(path+'/runs',json.dumps(dict(run_type='automated',case_ids=[])).encode(),failed,400)
        send(path+'/runs',body,failed,201)  # failures do not consume the key
        rid=call(f"/runs/{first['id']}")['results'][0]['id']
        image=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1sAAAAASUVORK5CYII=')
        upload_key=uuid.uuid4().hex
        ids=[]
        for boundary in ('one','two'):  # retries may use a different boundary
            raw=f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="screen.png"\r\nContent-Type: image/png\r\n\r\n'.encode()+image+f'\r\n--{boundary}--\r\n'.encode()
            att,_=send(f'/results/{rid}/attachments',raw,{'Content-Type':'multipart/form-data; boundary='+boundary,'Idempotency-Key':upload_key},201)
            ids.append(att['id'])
        self.assertEqual(ids[0],ids[1])
        # Field values containing separators must not collide with a different set of fields.
        def form(fields):
            parts=b''.join(f'--b\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in fields)
            return parts+b'--b\r\nContent-Disposition: form-data; name="file"; filename="screen.png"\r\nContent-Type: image/png\r\n\r\n'+image+b'\r\n--b--\r\n'
        mixed=uuid.uuid4().hex
        hb={'Content-Type':'multipart/form-data; boundary=b','Idempotency-Key':mixed}
        send(f'/results/{rid}/attachments',form([('caption','x'),('uploaded_by','y')]),hb,201)
        send(f'/results/{rid}/attachments',form([('caption','x\nv:uploaded_by=y')]),hb,409)
        self.assertEqual(len(call(f"/runs/{first['id']}")['results'][0]['attachments']),2)
def upload(path, name, content, expected=201):
    raw=f'--ledger\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()+content+b'\r\n--ledger--\r\n'
    req=urllib.request.Request(BASE+path,data=raw,headers={'Content-Type':'multipart/form-data; boundary=ledger'})
    try:
        with urllib.request.urlopen(req,timeout=30) as r:
            assert r.status==expected,(r.status,expected); return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code!=expected: raise AssertionError((e.code,e.read().decode())) from e
        return json.load(e)
class FileAttachments(unittest.TestCase):
    def test_file_attachments(self):
        app=call('/apps','POST',{'name':'Smoke '+uuid.uuid4().hex[:8]},201)
        case=call(f"/apps/{app['id']}/cases",'POST',dict(case_key='LOG-001',title='ログ',steps='開く',expected_result='表示',test_type='automated'),201)
        run=call(f"/apps/{app['id']}/runs",'POST',dict(run_type='automated',case_ids=[case['id']]),201)
        rid=call(f"/runs/{run['id']}")['results'][0]['id']
        path=f'/results/{rid}/attachments'
        log=b'11-24 10:00:00.000 E/AndroidRuntime: FATAL EXCEPTION: main\n'
        a=upload(path,'logcat.txt',log)
        self.assertEqual(a['mime_type'],'text/plain; charset=utf-8')
        self.assertEqual(upload(path,'flow.json',b'{"ok":true}')['mime_type'],'application/json')
        self.assertEqual(upload(path,'report.xml',b'<?xml version="1.0"?><testsuites/>')['mime_type'],'application/xml')
        h=upload(path,'page.log',b'<html><script>alert(1)</script></html>')
        self.assertEqual(h['mime_type'],'text/plain; charset=utf-8')  # never stored as HTML
        upload(path,'bad.json',b'{"ok":',400)
        upload(path,'page.html',b'<html></html>',400)
        upload(path,'tool.exe',b'MZ\x90\x00\x03\x00\x00\x00',400)
        upload(path,'empty.txt',b'',400)
        upload(path,'huge.log',b'a'*(20*1024*1024+1),413)
        with urllib.request.urlopen(BASE+f"/attachments/{a['id']}") as res:
            self.assertEqual(res.read(),log)
            self.assertTrue(res.headers['Content-Disposition'].startswith('attachment'))
            self.assertEqual(res.headers['X-Content-Type-Options'],'nosniff')
        self.assertEqual(len(call(f"/runs/{run['id']}")['results'][0]['attachments']),4)
def fetch_csv(path):
    with urllib.request.urlopen(BASE+path,timeout=15) as r:
        assert r.status==200,r.status
        assert r.headers['Content-Type'].startswith('text/csv'),r.headers['Content-Type']
        return r.read(),r.headers
def csv_rows(raw):
    assert raw.startswith(b'\xef\xbb\xbf'),'BOM'
    return list(csv.DictReader(io.StringIO(raw[3:].decode(),newline='')))
def csv_bytes(rows,fields):
    out=io.StringIO(newline='')
    w=csv.DictWriter(out,fieldnames=fields,lineterminator='\r\n'); w.writeheader(); w.writerows(rows)
    return out.getvalue().encode()
def import_csv(path,data,expected=200,name='edit.csv',by='smoke'):
    raw=(f'--b\r\nContent-Disposition: form-data; name="changed_by"\r\n\r\n{by}\r\n'
         f'--b\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: text/csv\r\n\r\n').encode()+data+b'\r\n--b--\r\n'
    body,_=send(path,raw,{'Content-Type':'multipart/form-data; boundary=b'},expected)
    return body
def disposition_name(headers):
    v=headers['Content-Disposition']
    return urllib.parse.unquote(re.search(r"filename\*=UTF-8''([^;]+)",v).group(1))
class CsvCases(unittest.TestCase):
    def test_cases_csv(self):
        tag=uuid.uuid4().hex[:8]
        app=call('/apps','POST',{'name':f'Smoke CSV/{tag}'},201)
        path=f"/apps/{app['id']}"
        base=dict(category='ログイン',precondition='',expected_result='表示',test_type='manual')
        a=call(path+'/cases','POST',dict(base,case_key='C-1',title='=SUM(1)',steps='- 開く\n- 押す',sort_order=1),201)
        b=call(path+'/cases','POST',dict(base,case_key='C-2',title='二件目',steps='開く',sort_order=2),201)
        raw,h=fetch_csv(path+'/cases/export?tz=Asia/Tokyo')
        self.assertRegex(disposition_name(h),rf'^Smoke CSV_{tag}_テスト項目_\d{{8}}_\d{{6}}\.csv$')
        self.assertIn(f'filename="app{app["id"]}_test-cases_',h['Content-Disposition'])
        self.assertIn(b"'=SUM(1)",raw)  # formula injection guard
        rows=csv_rows(raw)
        fields=list(rows[0].keys())
        self.assertEqual([r['case_key'] for r in rows],['C-1','C-2'])
        hist=len(call(f"/cases/{a['id']}/history"))
        rep=import_csv(path+'/cases/import',raw)  # unchanged round trip
        self.assertEqual((rep['applied'],rep['summary']),(True,dict(created=0,updated=0,unchanged=2,errors=0)))
        self.assertEqual(len(call(f"/cases/{a['id']}/history")),hist)
        self.assertEqual(call(path+'/cases/by-key/C-1')['title'],'=SUM(1)')
        rows[1]['title']='二件目(改)'; rows[0]['is_active']='false'
        rows.append(dict(rows[1],case_key='C-3',title='新規',updated_at=''))
        data=csv_bytes(rows,fields)
        dry=import_csv(path+'/cases/import?dry_run=true',data)
        self.assertEqual((dry['applied'],dry['summary']),(False,dict(created=1,updated=2,unchanged=0,errors=0)))
        self.assertEqual(dry['rows'][1]['changes']['title'],['二件目','二件目(改)'])
        self.assertEqual(call(path+'/cases/by-key/C-2')['title'],'二件目')  # dry run writes nothing
        self.assertTrue(import_csv(path+'/cases/import',data)['applied'])
        self.assertFalse(call(path+'/cases/by-key/C-1')['is_active'])
        self.assertEqual(call(path+'/cases/by-key/C-3')['title'],'新規')
        h2=call(f"/cases/{b['id']}/history")[0]
        self.assertEqual((h2['reason'],h2['changed_by']),('CSVインポート: edit.csv',ACTOR))
        # Partial columns keep the stored values; one bad row rejects the whole file.
        bad=csv_bytes([dict(case_key='C-2',title='x',steps='s',expected_result='e',test_type='manual'),
                       dict(case_key='C-4',title='y',steps='s',expected_result='e',test_type='手動')],
                      ['case_key','title','steps','expected_result','test_type'])
        rep=import_csv(path+'/cases/import',bad,422)
        self.assertEqual(rep['summary']['errors'],1)
        self.assertIn('test_type',rep['rows'][1]['error'])
        self.assertEqual(call(path+'/cases/by-key/C-2')['title'],'二件目(改)')
        flag=csv_bytes([dict(case_key='C-2',title='x',steps='s',expected_result='e',test_type='manual',is_active='有効')],
                       ['case_key','title','steps','expected_result','test_type','is_active'])
        self.assertEqual(import_csv(path+'/cases/import',flag,422)['summary']['errors'],1)
        sjis='case_key,title,steps,expected_result,test_type\r\nC-9,テスト,開く,表示,manual\r\n'.encode('cp932')
        self.assertIn('UTF-8',import_csv(path+'/cases/import',sjis,400)['message'])
        self.assertEqual(call(path+'/cases/by-key/C-9',expected=404)['message'],'テスト項目が見つかりません')
        call(path+'/cases/export?tz=Mars/Base',expected=400)
class CsvRuns(unittest.TestCase):
    def test_runs_csv(self):
        tag=uuid.uuid4().hex[:8]
        app=call('/apps','POST',{'name':f'Smoke Runs {tag}'},201)
        path=f"/apps/{app['id']}"
        base=dict(category='',precondition='',steps='開く',expected_result='表示',test_type='both')
        c1=call(path+'/cases','POST',dict(base,case_key='R-1',title='一',sort_order=1),201)
        c2=call(path+'/cases','POST',dict(base,case_key='R-2',title='二',sort_order=2),201)
        call(path+'/cases','POST',dict(base,case_key='R-3',title='三',sort_order=3),201)
        run=call(path+'/runs','POST',dict(run_type='manual',started_at='2026-11-26T06:30:00.123456Z',device_name='Pixel',case_ids=[c1['id'],c2['id']]),201)
        raw,h=fetch_csv(path+f'/runs/export?tz=Asia/Tokyo&from=2026-11-26&to=2026-11-26')
        self.assertRegex(disposition_name(h),rf'^Smoke Runs {tag}_実行履歴_\d{{8}}_\d{{6}}\.csv$')
        rows=csv_rows(raw); fields=list(rows[0].keys())
        self.assertEqual([(r['run_id'],r['case_key'],r['started_at'],r['case_title']) for r in rows],
                         [(str(run['id']),'R-1','2026-11-26 15:30:00+09:00','一'),(str(run['id']),'R-2','2026-11-26 15:30:00+09:00','二')])
        self.assertEqual(csv_rows(fetch_csv(path+'/runs/export?tz=UTC')[0])[0]['started_at'],'2026-11-26 06:30:00+00:00')
        self.assertEqual(fetch_csv(path+'/runs/export?tz=Asia/Tokyo&from=2026-11-27')[0].count(b'\n'),1)  # header only
        rep=import_csv(path+'/runs/import?tz=Asia/Tokyo',raw)
        self.assertEqual(rep['summary'],dict(created=0,updated=0,unchanged=2,errors=0))
        for r in rows: r['run_notes']='メモ'; r['finished_at']='2026/11/26 16:00'
        rows[0]['status']='passed'; rows[0]['actual_result']='OK'
        new=[dict(rows[0],run_id='NEW-a',run_type='automated',started_at='2026-11-27 09:00:00',finished_at='',case_key=k,status=st,actual_result='',comment='')
             for k,st in (('R-1','failed'),('R-3',''))]
        data=csv_bytes(rows+new,fields)
        dry=import_csv(path+'/runs/import?dry_run=true&tz=Asia/Tokyo',data)
        self.assertEqual(dry['summary'],dict(created=2,updated=1,unchanged=1,errors=0))  # run-level changes are reported on the run's first row
        self.assertEqual(dry['rows'][0]['changes']['run_notes'],['','メモ'])
        rep=import_csv(path+'/runs/import?tz=Asia/Tokyo',data)
        self.assertTrue(rep['applied'])
        got=call(f"/runs/{run['id']}")
        self.assertEqual((got['notes'],got['finished_at'][:19]),('メモ','2026-11-26T07:00:00'))
        r1=[r for r in got['results'] if r['test_case_id']==c1['id']][0]
        self.assertEqual((r1['status'],r1['actual_result']),('passed','OK'))
        self.assertEqual(call(f"/results/{r1['id']}/history")[0]['reason'],'CSVインポート: edit.csv')
        created=call(f"/runs/{rep['created_runs']['NEW-a']}")
        self.assertEqual((created['run_type'],created['started_at'][:19]),('automated','2026-11-27T00:00:00'))
        self.assertEqual(sorted(r['status'] for r in created['results']),['failed','not_run'])
        # Immutable run fields, unknown cases, inconsistent run cells and Japanese labels are rejected atomically.
        for change in (dict(run_type='automated'),dict(started_at='2026-11-26 15:31:00'),dict(case_key='R-3'),dict(status='成功')):
            bad=[dict(rows[0],**change),rows[1]]
            if 'case_key' not in change: bad[1]=dict(rows[1],comment='変更')
            rep=import_csv(path+'/runs/import?tz=Asia/Tokyo',csv_bytes(bad,fields),422)
            self.assertGreater(rep['summary']['errors'],0,change)
        self.assertEqual([r['comment'] for r in call(f"/runs/{run['id']}")['results']],['',''])
        mixed=[rows[0],dict(rows[1],device_name='別端末')]
        self.assertEqual(import_csv(path+'/runs/import?tz=Asia/Tokyo',csv_bytes(mixed,fields),422)['summary']['errors'],2)
        self.assertEqual(len(call(path+'/runs')),2)
class AppVersions(unittest.TestCase):
    def test_suite_inheritance_and_frozen_runs(self):
        app = call('/apps', 'POST', {'name': 'Versions ' + uuid.uuid4().hex[:8]}, 201)
        path = f"/apps/{app['id']}"
        definition = dict(case_key='LOGIN', title='ログイン', steps='v1の手順',
                          expected_result='ホーム', test_type='both')
        login = call(path + '/cases', 'POST', definition, 201)
        legacy = call(path + '/runs', 'POST',
                      {'run_type': 'manual', 'app_version': 'v1.0', 'case_ids': [login['id']]}, 201)
        self.assertIsNone(legacy['test_suite_version_id'])

        def register(label, **options):
            return call(path + '/versions', 'POST', {'version': label, **options}, 201)

        def create_run(label, **options):
            return call(path + '/runs', 'POST',
                        {'run_type': 'manual', 'app_version': label, **options}, 201)

        def results(run):
            return call(f"/runs/{run['id']}")['results']

        v1 = register('v1.1', use_catalog=True)
        v3 = register('v3', source_version_id=v1['id'])
        self.assertEqual(v1['test_suite_version_id'], v3['test_suite_version_id'])
        call(path + '/versions', 'POST', {'version': 'v2'}, 400)

        before = create_run('v3', case_keys=['LOGIN'])
        edit = {'app_version': 'v3', 'test_suite_version_id': v3['test_suite_version_id'],
                'action': 'edit', 'case': {**definition, 'steps': 'v3の手順'}}
        target = path + f"/version-cases/{login['id']}"
        changed = call(target, 'POST', edit)
        call(target, 'POST', edit, 409)
        self.assertNotEqual(changed['test_suite_version_id'], v1['test_suite_version_id'])

        extra = call(path + '/cases', 'POST', {**definition, 'case_key': 'V3-ONLY'}, 201)
        included = call(path + f"/version-cases/{extra['id']}", 'POST', {
            'app_version': 'v3', 'test_suite_version_id': changed['test_suite_version_id'],
            'action': 'include',
        })
        v31 = register('v3.1')
        hotfix = register('v1.1.1')
        self.assertEqual(v31['test_suite_version_id'], included['test_suite_version_id'])
        self.assertEqual(hotfix['test_suite_version_id'], v1['test_suite_version_id'])

        # Renaming and disabling the catalog entry doesn't alter a published suite.
        call(f"/cases/{login['id']}", 'PUT', {**definition, 'case_key': 'RENAMED', 'is_active': False})
        old = create_run('v1.1.1', case_keys=['LOGIN'])
        self.assertEqual([r['case_snapshot']['steps'] for r in results(old)], ['v1の手順'])
        newer = create_run('v3.1')
        self.assertEqual([r['case_snapshot']['steps'] for r in results(newer)], ['v3の手順', 'v1の手順'])
        self.assertEqual([r['case_snapshot']['steps'] for r in results(before)], ['v1の手順'])
        call(f"/runs/{old['id']}/results/by-key/LOGIN", 'PATCH', {'status': 'passed'})
        call(f"/runs/{old['id']}", 'PATCH', {'app_version': 'v3'}, 400)
        for invalid in [{'app_version': 'v1.0'}, {'app_version': 'v1.1.1', 'case_ids': [extra['id']]}]:
            call(path + '/runs', 'POST', {'run_type': 'manual', **invalid}, 400)

        rerun = call(path + '/runs', 'POST', {'run_type': 'manual', 'source_run_id': before['id']}, 201)
        self.assertEqual(rerun['test_suite_version_id'], before['test_suite_version_id'])
        self.assertEqual([(r['case_snapshot']['steps'], r['status']) for r in results(rerun)],
                         [('v1の手順', 'not_run')])
        imported = import_csv(path + '/runs/import', csv_bytes([{
            'run_id': 'NEW-1', 'run_type': 'manual', 'app_version': 'v1.1.1',
            'started_at': '2026-01-01T00:00:00Z', 'case_key': 'LOGIN', 'status': 'passed',
        }], ['run_id', 'run_type', 'app_version', 'started_at', 'case_key', 'status']))
        imported_run = call(f"/runs/{imported['created_runs']['NEW-1']}")
        self.assertEqual(imported_run['test_suite_version_id'], v1['test_suite_version_id'])
        self.assertEqual(imported_run['results'][0]['case_snapshot']['case_key'], 'LOGIN')

        # An omitted order preserves the saved value, while explicit zero resets it.
        extra_target = path + f"/version-cases/{extra['id']}"
        suite_id = v31['test_suite_version_id']
        for order, expected_keys in [
            ({'sort_order': -1}, ['V3-ONLY', 'LOGIN']),
            ({}, ['V3-ONLY', 'LOGIN']),
            ({'sort_order': 0}, ['LOGIN', 'V3-ONLY']),
        ]:
            revised = call(extra_target, 'POST', {
                'app_version': 'v3.1', 'test_suite_version_id': suite_id,
                'action': 'edit', 'case': {**definition, **order},
            })
            suite_id = revised['test_suite_version_id']
            suite = call(path + '/version-cases?app_version=v3.1')
            snapshots = [r['case_snapshot'] for r in results(create_run('v3.1'))]
            self.assertEqual([c['case_key'] for c in suite['cases']], expected_keys)
            self.assertEqual([c['case_key'] for c in snapshots], expected_keys)

        # Each version lists only its own results. Runs recorded before the version was
        # registered are matched by the version text.
        def recent(label):
            suite = call(path + '/version-cases?app_version=' + label)
            case = next(c for c in suite['cases'] if c['case_key'] == 'LOGIN')
            return [(r['test_run_id'], r['status']) for r in case['recent_results']]
        self.assertEqual(recent('v1.1.1'), [(old['id'], 'passed'), (imported_run['id'], 'passed')])
        self.assertEqual({status for _, status in recent('v3.1')}, {'not_run'})
        self.assertEqual(len(recent('v3.1')), 2)
        self.assertEqual(recent('v1.1'), [])
        register('v1.0', source_version_id=v1['id'])
        self.assertEqual(recent('v1.0'), [(legacy['id'], 'not_run')])

        # Case CSV with app_version changes only that version.
        def version_cases(label):
            return {c['case_key']: c for c in call(path + '/version-cases?app_version=' + label)['cases']}
        import_path = path + '/cases/import?app_version=v1.0'
        columns = ['case_key', 'title', 'steps', 'expected_result', 'test_type']
        row = {**definition, 'title': 'CSVで変更'}
        added = {**definition, 'case_key': 'CSV-NEW'}
        existing = {**definition, 'case_key': 'V3-ONLY', 'title': 'CSVで追加'}
        content = csv_bytes([row, added, existing], columns)
        others = version_cases('v1.1'), version_cases('v3.1')
        catalog = {c['case_key']: c['title'] for c in call(path + '/cases')}
        preview = import_csv(import_path + '&dry_run=true', content)
        self.assertEqual((preview['summary']['created'], preview['summary']['updated']), (2, 1))
        self.assertEqual(set(version_cases('v1.0')), {'LOGIN'})
        self.assertTrue(import_csv(import_path, content)['applied'])
        imported_cases = version_cases('v1.0')
        self.assertEqual({k: c['title'] for k, c in imported_cases.items()},
                         {'LOGIN': 'CSVで変更', 'CSV-NEW': 'ログイン', 'V3-ONLY': 'CSVで追加'})
        self.assertEqual(imported_cases['LOGIN']['id'], login['id'])
        self.assertEqual(imported_cases['V3-ONLY']['id'], extra['id'])
        self.assertEqual((version_cases('v1.1'), version_cases('v3.1')), others)
        self.assertEqual({c['case_key']: c['title'] for c in call(path + '/cases')}, {**catalog, 'CSV-NEW': 'ログイン'})
        self.assertEqual(import_csv(import_path, content)['summary']['unchanged'], 3)
        # The catalog entry renamed above is the same case as LOGIN, so it cannot be added twice.
        for bad in [{**definition, 'case_key': 'RENAMED'}, {**row, 'is_active': 'false'}]:
            self.assertEqual(import_csv(import_path, csv_bytes([bad], columns + ['is_active']), 422)['summary']['errors'], 1)
        import_csv(path + '/cases/import?app_version=none', content, 404)
        raw, headers = fetch_csv(path + '/cases/export?app_version=v1.0')
        self.assertIn('_v1.0_テスト項目_', disposition_name(headers))
        self.assertEqual({r['case_key']: r['title'] for r in csv_rows(raw)},
                         {k: c['title'] for k, c in imported_cases.items()})
        self.assertEqual(import_csv(import_path, raw)['summary']['unchanged'], 3)


class Access(unittest.TestCase):
    """Login, roles, machine tokens, attachment deletion and the activity log."""
    def member(self):
        name='smoke-'+uuid.uuid4().hex[:8]
        user=call('/users','POST',{'login_id':name,'password':'smoke-pass-1','role':'member'},201)
        s=new_session()
        self.assertEqual(raw_call(s,'/login','POST',{'login_id':name,'password':'smoke-pass-1'})[0],200)
        self.addCleanup(lambda: call(f"/users/{user['id']}",'PATCH',{'is_active':False}))
        return s,user
    def result(self):
        app=call('/apps','POST',{'name':'Smoke Access '+uuid.uuid4().hex[:8]},201)
        case=call(f"/apps/{app['id']}/cases",'POST',dict(case_key='A-1',title='t',steps='s',expected_result='e',test_type='automated'),201)
        run=call(f"/apps/{app['id']}/runs",'POST',{'run_type':'automated','case_ids':[case['id']]},201)
        return app,run,call(f"/runs/{run['id']}")['results'][0]
    def test_login_required(self):
        anonymous=new_session()
        for path in ['/apps','/runs/1','/attachments/1','/me','/users','/activity']: self.assertEqual(raw_call(anonymous,path)[0],401,path)
        self.assertEqual(raw_call(anonymous,'/apps','POST',{'name':'x'})[0],401)
        self.assertEqual(raw_call(anonymous,'/health')[0],200)
        self.assertEqual(raw_call(anonymous,'/login','POST',{'login_id':LOGIN_ID,'password':'wrong-password'})[0],401)
        self.assertEqual(raw_call(anonymous,'/login','POST',{'login_id':'no-such-user','password':'wrong-password'})[0],401)
        self.assertEqual(raw_call(anonymous,'/apps',headers={'Cookie':'ledger_session=forged'})[0],401)
        self.assertEqual(raw_call(anonymous,'/apps',headers={'Authorization':'Bearer trp_forged'})[0],401)
    def test_users(self):
        s,user=self.member()
        for path,method,body in [('/users','GET',None),('/users','POST',{}),(f"/users/{user['id']}",'PATCH',{'role':'admin'}),('/tokens','GET',None),('/tokens','POST',{'name':'x'}),('/activity','GET',None),('/deletions','GET',None),('/deletions/1/approve','POST',{})]:
            self.assertEqual(raw_call(s,path,method,body)[0],403,path)
        self.assertNotIn('password_hash',json.dumps(call('/users')))
        call('/users','POST',{'login_id':user['login_id'].upper(),'password':'smoke-pass-1','role':'member'},409)
        call('/users','POST',{'login_id':'x'+uuid.uuid4().hex[:8],'password':'short','role':'member'},400)
        # Changing the password signs out other sessions only.
        other=new_session(); raw_call(other,'/login','POST',{'login_id':user['login_id'],'password':'smoke-pass-1'})
        self.assertEqual(raw_call(s,'/me/password','PUT',{'current_password':'wrong','new_password':'smoke-pass-2'})[0],400)
        self.assertEqual(raw_call(s,'/me/password','PUT',{'current_password':'smoke-pass-1','new_password':'smoke-pass-2'})[0],200)
        self.assertEqual((raw_call(s,'/me')[0],raw_call(other,'/me')[0]),(200,401))
        call(f"/users/{user['id']}",'PATCH',{'is_active':False})
        self.assertEqual(raw_call(s,'/me')[0],401)
        self.assertEqual(raw_call(s,'/login','POST',{'login_id':user['login_id'],'password':'smoke-pass-2'})[0],401)
    def test_last_admin_stays(self):
        admins=[u for u in call('/users') if u['role']=='admin' and u['is_active']]
        if len(admins)!=1: self.skipTest('管理者が複数いる環境では確認しない')
        call(f"/users/{admins[0]['id']}",'PATCH',{'role':'member'},400)
        call(f"/users/{admins[0]['id']}",'PATCH',{'is_active':False},400)
    def test_logout(self):
        s,_=self.member()
        self.assertEqual(raw_call(s,'/logout','POST',{})[0],200)
        self.assertEqual(raw_call(s,'/me')[0],401)
    def test_changed_by_is_the_caller(self):
        _,_,r=self.result()
        call(f"/results/{r['id']}",'PUT',{'status':'passed','changed_by':'someone else'})
        self.assertEqual(call(f"/results/{r['id']}/history")[0]['changed_by'],ACTOR)
    def test_machine_token(self):
        app,run,r=self.result()
        made=call('/tokens','POST',{'name':'Smoke CI'},201)
        self.assertNotIn(made['token'],json.dumps(call('/tokens')))
        s=new_session(); auth={'Authorization':'Bearer '+made['token']}
        self.assertEqual(raw_call(s,f"/runs/{run['id']}",headers=auth)[0],200)
        self.assertEqual(raw_call(s,f"/runs/{run['id']}/results/by-key/A-1",'PATCH',{'status':'passed','changed_by':'maestro-runner'},auth)[0],200)
        self.assertEqual(call(f"/results/{r['id']}/history")[0]['changed_by'],'Smoke CI（maestro-runner）')
        for path,method,body in [('/apps','POST',{'name':'x'}),(f"/apps/{app['id']}",'PUT',{'name':'x'}),('/users','GET',None),('/activity','GET',None),('/tokens','POST',{'name':'x'}),('/attachments/1/deletion','POST',{'reason':'x'}),('/me/password','PUT',{})]:
            self.assertEqual(raw_call(s,path,method,body,auth)[0],403,path)
        call(f"/tokens/{made['id']}/revoke",'POST',{})
        self.assertEqual(raw_call(s,'/apps',headers=auth)[0],401)
    def test_attachment_deletion(self):
        _,run,r=self.result()
        member,user=self.member()
        a=upload(f"/results/{r['id']}/attachments",'face.txt',b'face')
        b=upload(f"/results/{r['id']}/attachments",'keep.txt',b'keep')
        url=f"/attachments/{a['id']}"
        status,body,headers=raw_call(member,url)
        self.assertEqual((status,body,headers['Cache-Control']),(200,b'face','no-store'))
        self.assertEqual(raw_call(member,url+'/deletion','POST',{'reason':' '})[0],400)
        status,body,_=raw_call(member,url+'/deletion','POST',{'reason':'顔が写っている'})
        self.assertEqual(status,201); request=json.loads(body)
        self.assertEqual((request['status'],request['requested_by']),('pending',user['login_id']))
        self.assertEqual(raw_call(member,url+'/deletion','POST',{'reason':'再'})[0],409)
        # Hidden from members at once, including the requester; an administrator can still check it.
        self.assertEqual(raw_call(member,url)[0],403)
        self.assertEqual(raw_call(urllib.request._opener,url)[0],200)
        shown={x['id']:x for x in call(f"/runs/{run['id']}")['results'][0]['attachments']}
        self.assertEqual(shown[a['id']]['deletion']['reason'],'顔が写っている')
        self.assertIsNone(shown[b['id']]['deletion'])
        # Rejecting brings it back, approving removes it for good.
        call(f"/deletions/{request['id']}/reject",'POST',{'note':'確認済み'})
        self.assertEqual(raw_call(member,url)[0],200)
        again=call(url+'/deletion','POST',{'reason':'やはり削除'},201)
        call(f"/deletions/{again['id']}/approve",'POST',{})
        call(f"/deletions/{again['id']}/approve",'POST',{},409)
        call(f"/deletions/{again['id']}/reject",'POST',{},409)
        call(url,expected=404)
        self.assertEqual([x['id'] for x in call(f"/runs/{run['id']}")['results'][0]['attachments']],[b['id']])
        record=next(d for d in call('/deletions') if d['id']==again['id'])
        self.assertEqual((record['status'],record['file_name'],record['decided_by'],record['case_key']),('approved','face.txt',ACTOR,'A-1'))
        actions=[(x['actor'],x['action']) for x in call('/activity')]
        for want in [(user['login_id'],'添付の削除を申請'),(ACTOR,'添付の削除を却下'),(ACTOR,'添付の削除を承認'),(ACTOR,'ファイルを添付')]: self.assertIn(want,actions)
    def test_activity_log(self):
        before=call('/activity')[0]['id']
        app,run,_=self.result()
        raw_call(new_session(),'/login','POST',{'login_id':'nobody','password':'secret-typo'})
        call('/apps','POST',{'name':' '},400)
        entries=[x for x in call('/activity') if x['id']>before]
        actions=[x['action'] for x in entries]
        for want in ['アプリを追加','テスト項目を追加','実行回を作成','ログイン失敗']: self.assertIn(want,actions)
        self.assertEqual(actions.count('アプリを追加'),1) # the rejected request is not a change
        self.assertNotIn('secret-typo',json.dumps(entries))
        self.assertTrue(all(x['id']<before for x in call(f'/activity?before={before}')))

if __name__=='__main__':unittest.main(verbosity=2)
