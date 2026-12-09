"""Checkpointed inference. Explicit Test opt-in; never uploads automatically."""
import argparse,json,os,re,sys,subprocess
from importlib.metadata import version
from pathlib import Path
from collections import Counter
from gate0 import sha,rows
from competition_engine import questions,ScopedRegistry,solve
from extended_evidence import verify_model
from universal_numeric import validate as validate_numeric
from universal_formats import fingerprint as format_fingerprint
ROOT=Path(__file__).resolve().parent
MODULES=('universal_numeric.py','universal_formats.py','structured_lookup.py','competition_runner.py','competition_engine.py','native_sources.py','gate0.py','table_intelligence.py','geo_intelligence.py','question_planner.py','compiled_solver.py','compiled_solver_v2.py','extended_evidence.py','grounded_evidence.py','hybrid_solver.py','gate3_evidence_worker.py')
def atomic(p,s):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_name(p.name+'.tmp')
    with tmp.open('w',encoding='utf-8',newline='\n') as f:f.write(s);f.flush();os.fsync(f.fileno())
    os.replace(tmp,p)
def save(p,state):atomic(p,json.dumps(state,ensure_ascii=False,indent=2,default=str,allow_nan=False)+'\n')
def template_ids(data,qs,split):
    ids=[q['ID'] for q in qs]
    if split=='Test':
        sample=re.findall(r'^## ([^\r\n]+)$',(data/'SampleSubmission.md').read_text(encoding='utf-8-sig'),re.M)
        if sample!=ids:raise ValueError('SampleSubmission IDs/order mismatch')
    return ids
def fingerprint(data,split,live,model,timeout):
    files=[split+'.csv','SourceManifest.csv']+(['SampleSubmission.md'] if split=='Test' else [])
    return {'split':split,'live':live,'model':model,'timeout':timeout,'formats':format_fingerprint(),'inputs':{n:sha(data/n) for n in files},'code':{n:sha(ROOT/n) for n in MODULES},'python':sys.version.split()[0],'packages':{n:version(n) for n in ('openpyxl','shapely','pyproj','pypdf','python-docx','defusedxml')}}
def line(s):return ' '.join(str(s).replace('|',' / ').split()).replace('<','&lt;').replace('>','&gt;')
def evidence_rows(q,r,manifest):
    allowed=set(json.loads(q['Source_IDs']));out=[];seen=set()
    def add(e,claim):
        sid=e['source_id'];loc=e['locator']
        if sid not in allowed or sid not in manifest or e['sha256']!=manifest[sid]['SHA256'] or e['original_file']!=manifest[sid]['Original_File'] or not isinstance(loc,str) or not loc.strip():raise ValueError('Invalid evidence scope/provenance')
        v=f"- {sid} | {line(e['original_file'])}, {line(loc)} | {line(claim)}"
        if v not in seen:seen.add(v);out.append(v)
    if r.get('route')=='universal_numeric' and r.get('answer'):
        for x in validate_numeric(q,r):
            add(x['evidence'],r['plan']['op']+' operand: '+str(x['number'])+' '+x['unit']+'; raw record: '+x['evidence']['value'])
    elif r.get('route')=='deterministic_v2' and r.get('answer'):
        for k in r['final']['ids']:
            x=r['ledger'][k]
            for e in x['evidence']:add(e,x['label']+': '+str(x['value']))
    elif r.get('answer'):
        if r.get('status')!='CANDIDATE_REQUIRES_REVIEW' or not isinstance(r.get('evidence'),dict) or r['answer'] not in r['evidence']['value']:raise ValueError('Unverified extractive answer')
        add(r['evidence'],r['answer'])
    if r.get('answer') and not out:raise ValueError('Answer without evidence')
    return out
def render(qs,records,manifest):
    ids=[q['ID'] for q in qs]
    if len(ids)!=len(set(ids)) or set(ids)!=set(records):raise ValueError('Incomplete or duplicate result IDs')
    chunks=['# Submission']
    for q in qs:
        r=records[q['ID']];ev=evidence_rows(q,r,manifest)
        answer=r.get('answer') or 'Insufficient evidence to provide a supported answer.'
        answer='\n'.join(line(x) for x in str(answer).splitlines() if x.strip())
        answer='\n'.join('\\'+x if x.startswith('#') else x for x in answer.splitlines())
        chunks.append('## '+q['ID']+'\n\n'+answer+'\n\n### Evidence\n'+'\n'.join(ev))
    md='\n\n'.join(chunks)+'\n'
    if re.findall(r'^## (.+)$',md,re.M)!=ids or len(re.findall(r'^### Evidence$',md,re.M))!=len(ids):raise ValueError('Markdown structure mismatch')
    return md
def worker(data,q,split,live,timeout):
    req={'data':str(data),'q':q,'split':split,'live':live}
    try:
        p=subprocess.run([sys.executable,str(ROOT/'competition_runner.py'),'--worker'],input=json.dumps(req,ensure_ascii=True),encoding='utf-8',capture_output=True,timeout=timeout,check=True)
        return json.loads(p.stdout)
    except subprocess.TimeoutExpired as exc:
        # Child was killed but server-side generation may still be active.
        # One model call at its full generation cap is reserved; never retry.
        if not live:raise
        return {'id':q['ID'],'split':split,'status':'UNRESOLVED','answer':None,
                'route':'worker_timeout','error':f'{type(exc).__name__}: worker exceeded {timeout}s',
                'model_calls':1,'generated_tokens':96,'token_cap':96,
                'usage_accounting':'upper_bound','observed_generated_tokens':None,
                'raw_response':None,'seconds':timeout} 
def validate_budget(r,live):
    calls=r.get('model_calls');tokens=r.get('generated_tokens')
    if type(calls) is not int or not 0<=calls<=1 or (not live and calls):raise ValueError('Call count violates runner budget')
    if type(tokens) is not int or not 0<=tokens<=96 or (calls==0 and tokens!=0):raise ValueError('Missing or invalid token telemetry')
    accounting=r.get('usage_accounting')
    if accounting is not None:
        if accounting=='upper_bound':
            if not (live and calls==1 and tokens==96 and r.get('token_cap')==96
                    and r.get('observed_generated_tokens') is None and r.get('status')=='UNRESOLVED'
                    and r.get('answer') is None and isinstance(r.get('error'),str)
                    and (r.get('raw_response') is None or
                         (isinstance(r.get('raw_response'),dict) and
                          type(r['raw_response'].get('eval_count')) is not int))):
                raise ValueError('Invalid reserved upper-bound accounting')
        elif accounting=='measured':
            if (calls!=1 or r.get('observed_generated_tokens')!=tokens or
                r.get('token_cap')!=96 or not isinstance(r.get('raw_response'),dict)
                or r['raw_response'].get('eval_count')!=tokens):
                raise ValueError('Measured token telemetry mismatch')
        else:raise ValueError('Unknown token accounting method')
def summarize(records,total):
    values=list(records.values())
    return {
        'completed':len(values),
        'total':total,
        'statuses':dict(Counter(r['status'] for r in values)),
        'model_calls_known_or_reserved':sum(r.get('model_calls') or 0 for r in values),
        'generated_tokens_known':sum(r.get('generated_tokens') or 0 for r in values if r.get('usage_accounting')!='upper_bound'),
        'generated_tokens_reserved_upper_bound':sum(r.get('generated_tokens') or 0 for r in values if r.get('usage_accounting')=='upper_bound'),
        'reserved_upper_bound_calls':sum(r.get('usage_accounting')=='upper_bound' for r in values),
        'unknown_usage':sum(r.get('model_calls') is None or r.get('generated_tokens') is None for r in values),
    }

def run(a):
    data=Path(a.data).resolve();checkpoint=Path(a.checkpoint);output=Path(a.output)
    if checkpoint.resolve()==output.resolve():raise ValueError('Checkpoint and output must differ')
    if a.split=='Test' and (not a.allow_test_inference or not a.live):raise ValueError('Test requires --allow-test-inference and --live; no training/adaptation')
    if not 1<=a.timeout<=120 or a.max_questions is not None and a.max_questions<1:raise ValueError('Invalid time/question limit')
    qs=questions(data,a.split);ids=template_ids(data,qs,a.split);model=verify_model() if a.live else None
    manifest={}
    for row in rows(data/'SourceManifest.csv'):
        if row['Source_ID'] in manifest:raise ValueError('Duplicate manifest IDs')
        manifest[row['Source_ID']]=row
    verified=set()
    for q in qs:
        reg=ScopedRegistry(data,q,a.split)
        for sid in reg.records:
            if sid not in verified:reg.resolve(sid);verified.add(sid)
    meta=fingerprint(data,a.split,a.live,model,a.timeout)
    if checkpoint.exists():
        if not a.resume:raise ValueError('Existing checkpoint; use --resume or new path')
        state=json.loads(checkpoint.read_text(encoding='utf-8'))
        if state['fingerprint']!=meta or state['ids']!=ids:raise ValueError('Checkpoint inputs/code/model/config changed')
    else:
        if a.resume:raise ValueError('No checkpoint to resume')
        state={'fingerprint':meta,'ids':ids,'records':{},'inflight':None,'status':'RUNNING'};save(checkpoint,state)
    if set(state['records'])-set(ids):raise ValueError('Unknown checkpoint result ID')
    if state.get('inflight'):
        if not a.skip_interrupted:raise ValueError('Interrupted question: verify Ollama idle, then --resume --skip-interrupted (no automatic retry)')
        key=state['inflight'];state['records'][key]={'id':key,'status':'UNRESOLVED','answer':None,'model_calls':None,'generated_tokens':None,'error':'Interrupted; no retry; usage unknown'};state['inflight']=None;save(checkpoint,state)
    count=0
    for q in qs:
        key=q['ID']
        if key in state['records']:continue
        if a.max_questions is not None and count>=a.max_questions:break
        state['inflight']=key;state['status']='RUNNING';save(checkpoint,state)
        r=None
        try:
            r=worker(data,q,a.split,a.live,a.timeout)
            if r.get('id')!=key or r.get('split')!=a.split:raise ValueError('Worker ID/split mismatch')
            validate_budget(r,a.live);evidence_rows(q,r,manifest)
            if r.get('model_calls') and verify_model()!=model:raise ValueError('Checkpoint changed during inference')
        except Exception as exc:
            state['status']='HALTED';state['last_error']=f'{type(exc).__name__}: {exc}';state['last_worker_result']=r;save(checkpoint,state)
            print('HALTED',key,state['last_error'],flush=True);return 2
        state['records'][key]=r;state['inflight']=None;state.pop('last_error',None);state.pop('last_worker_result',None);save(checkpoint,state);count+=1
        print(f'{len(state["records"])}/{len(ids)}',key,r['status'],r.get('route'),'calls=',r.get('model_calls'),'seconds=',r.get('seconds'),flush=True)
        # Unknown actual generation due to timeout: the call has been charged its
        # full 96-token reservation and recorded. Stop before issuing another
        # request; the operator must confirm Ollama is idle before --resume.
        if r.get('usage_accounting')=='upper_bound':
            state['status']='PAUSED_AFTER_RESERVED_CALL';state['metrics']=summarize(state['records'],len(ids));save(checkpoint,state)
            print('PAUSED_AFTER_RESERVED_CALL; measured tokens unavailable; 96-token upper bound charged; verify ollama ps before --resume',flush=True)
            return 3
    done=len(state['records'])==len(ids);state['status']='COMPLETE' if done else 'PAUSED';state['metrics']=summarize(state['records'],len(ids));save(checkpoint,state)
    if done and a.split=='Test' and state['metrics']['unknown_usage']:
        state['status']='EXPORT_BLOCKED_UNKNOWN_USAGE';save(checkpoint,state);print('EXPORT BLOCKED: unknown model telemetry');return 2
    if done:
        atomic(output,render(qs,state['records'],manifest));state['output_sha256']=sha(output);save(checkpoint,state)
    print(json.dumps(state['metrics'],indent=2));print('RUNNER:',state['status'],'; export:',str(output) if done else 'not created');return 0
def main():
    if sys.argv[1:]==['--worker']:
        req=json.load(sys.stdin);r=solve(req['data'],req['q'],req['split'],req['live']);print(json.dumps(r,ensure_ascii=True,default=str,allow_nan=False));return 0
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--split',choices=('Train','Test'),default='Train');p.add_argument('--live',action='store_true');p.add_argument('--allow-test-inference',action='store_true');p.add_argument('--checkpoint',required=True);p.add_argument('--output',required=True);p.add_argument('--resume',action='store_true');p.add_argument('--skip-interrupted',action='store_true');p.add_argument('--max-questions',type=int);p.add_argument('--timeout',type=int,default=90);a=p.parse_args()
    lock=Path(a.checkpoint+'.lock');lock.parent.mkdir(parents=True,exist_ok=True)
    try:fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(fd,str(os.getpid()).encode());os.close(fd)
    except FileExistsError:raise SystemExit('Checkpoint locked; check process before removing stale lock')
    try:return run(a)
    finally:lock.unlink(missing_ok=True)
if __name__=='__main__':raise SystemExit(main())
