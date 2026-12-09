"""Development-only routing: deterministic V2 first, extractive fallback for review.
No Test mode and no automatic acceptance of generated answers.
"""
import argparse,json,subprocess,sys,time
from pathlib import Path
from compiled_solver_v2 import solve as deterministic
from question_planner import public_questions
from extended_evidence import retrieve,verify_model
ROOT=Path(__file__).resolve().parent

def bounded_extract(q,candidates,timeout=75):
    # Worker gets only the public question fields and already authorized evidence.
    request={'question':{k:q[k] for k in ('ID','Domain','Question','Context','Source_IDs')},'candidates':candidates}
    try:
        p=subprocess.run([sys.executable,str(ROOT/'gate3_evidence_worker.py')],input=json.dumps(request,ensure_ascii=True),encoding='utf-8',capture_output=True,timeout=min(75,timeout),check=True)
        return json.loads(p.stdout)
    except Exception as e:
        return {'status':'UNRESOLVED','answer':None,'error':f'{type(e).__name__}: {e}',
                'model_calls':1,'generated_tokens':96,'token_cap':96,
                'observed_generated_tokens':None,'usage_accounting':'upper_bound',
                'raw_response':None,'worker_timeout_or_failure':True}

def solve(data,q,live=False):
    t=time.monotonic();base=deterministic(data,q)
    if base['answer']:
        return {**base,'route':'deterministic_v2'}
    candidates,diagnostics=retrieve(data,q)
    result={'id':q['ID'],'route':'extractive_fallback','status':'UNRESOLVED','answer':None,'baseline_error':base['error'],'candidates':candidates,'diagnostics':diagnostics,'model_calls':0,'generated_tokens':0,'test_predictions':0}
    if live and candidates:
        result['checkpoint']=verify_model();result.update(bounded_extract(q,candidates))
        # A verified extract is evidence, not a guaranteed semantically complete answer.
        if result['status']=='CANDIDATE_REQUIRES_REVIEW':
            result['answer']=result['answer']+' ('+result['evidence']['original_file']+', '+result['evidence']['locator']+')'
    result['seconds']=round(time.monotonic()-t,4);return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data',type=Path,required=True);p.add_argument('--question-id',required=True);p.add_argument('--live',action='store_true');p.add_argument('--report',type=Path,required=True);a=p.parse_args()
    questions=[q for q in public_questions(a.data) if q['ID']==a.question_id]
    if len(questions)!=1:raise SystemExit('Unknown or duplicate Train ID')
    r=solve(a.data,questions[0],a.live);a.report.write_text(json.dumps(r,ensure_ascii=False,indent=2,default=str),encoding='utf-8');print(r['route'],r['status'],'calls=',r['model_calls'],'seconds=',r['seconds']);print(r['answer'] or 'No answer; inspect candidates in report')
