"""Conservative, development-only evidence constraints. No Test access.
Named/temporal literal matching is a precision guard, not semantic entailment.
"""
import re, unicodedata, time
from extended_evidence import retrieve
from hybrid_solver import bounded_extract
from compiled_solver_v2 import solve as deterministic

YEAR = re.compile(r'(?<![\w\d])(?:19|20)\d{2}(?![\w\d])')
IDENT = re.compile(r'\b[A-Za-z]{1,12}[-/]\d+[A-Za-z0-9/-]*\b')
NAME = re.compile(r'\b[A-Z][a-z]+(?:[-’\'][A-Z]?[a-z]+)*\b')
# Words with syntactic capitalization at a sentence start are not entity anchors.
LEADING = re.compile(r'(?:^|[.!?]\s+)[A-Z][a-z]+\b')
MONTH = r'January|February|March|April|May|June|July|August|September|October|November|December'
DATE = re.compile(r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:'+MONTH+r')\s+\d{4}|(?:'+MONTH+r')\s+\d{1,2},?\s+\d{4})\b',re.I)
CLOCK = re.compile(r'(?<!\d)(?:[01]\d|2[0-3]):[0-5]\d(?!\d)')
STATE = re.compile(r'\b(?:draft|preliminary|proposed|requested|rejected|cancelled|canceled|withdrawn|superseded|not approved|no decision)\b',re.I)
FINAL = re.compile(r'\b(?:final|definitive|approved|endorsed|adopted)\b',re.I)


def norm(s):return unicodedata.normalize('NFKC',s).casefold()

def anchors(question):
    q=unicodedata.normalize('NFKC',question)
    lead={m.end() for m in LEADING.finditer(q)}
    result=[]
    for kind,rx in [('year',YEAR),('identifier',IDENT),('name_literal',NAME)]:
        for m in rx.finditer(q):
            if kind=='name_literal' and (m.end() in lead or any(a['kind']=='identifier' and m.group() in a['value'].split('-') for a in result)):continue
            if not any(norm(a['value'])==norm(m.group()) for a in result):result.append({'kind':kind,'value':m.group()})
    return result

def literal_present(text,value):
    return re.search(r'(?<!\w)'+re.escape(norm(value))+r'(?!\w)',norm(text)) is not None

def constrain(question,candidates):
    req=anchors(question); allowed=[]; rejected=[]
    for c in candidates:
        missing=[a for a in req if not literal_present(c['evidence']['value'],a['value'])]
        if missing:rejected.append({'id':c['id'],'missing':missing})
        else:allowed.append(c)
    return allowed,{'required_literals':req,'rejected':rejected,'eligible_ids':[c['id'] for c in allowed]}

def temporal_kind(q):
    # Only narrow, single-fact questions. Multi-part or comparative dates go to the model/review.
    if len(re.findall(r'\?',q))>1 or re.search(r'\b(?:compare|between|difference|how many|duration|and|or)\b',q,re.I):return None
    if re.search(r'\b(?:at what time|what time)\b',q,re.I):return 'clock'
    if re.search(r'\b(?:what (?:is|was) the .*\bdate|on what date|until when)\b',q,re.I):return 'date'
    return None

def typed_extract(question,candidates):
    kind=temporal_kind(question)
    if not kind or not anchors(question):return None
    # Require a matching event role as well as a value of the expected type.
    if kind=='clock' and re.search(r'\b(?:end|ends|finish|close)\b',question,re.I):
        role=r'\b(?:end|ends|ended|finish|finishes|close|closes)\b'
    elif kind=='clock' and re.search(r'\b(?:start|begin|depart)\b',question,re.I):
        role=r'\b(?:start|starts|begin|begins|depart|departs)\b'
    elif kind=='date' and re.search(r'\b(?:approval|approved|award|endorsed)\b',question,re.I):
        role=r'\b(?:approval|approved|awarded|endorsed|adopted)\b'
    elif kind=='date' and re.search(r'\b(?:valid|validity|expiry|expiration|expires)\b',question,re.I):
        role=r'\b(?:valid_until|valid until|expiry|expiration|expires)\b'
    else:return None
    rx=CLOCK if kind=='clock' else DATE
    found={}; blocked=[]
    for c in candidates:
        s=c['evidence']['value']; matches=list(rx.finditer(s))
        if not matches:continue
        if not re.search(role,s,re.I):continue
        if re.search(r'\b(?:not|never|no|unconfirmed|tentative|estimated)\b',s,re.I):
            blocked.append(c['id']);continue
        # Do not infer from draft/rejected evidence, or date mentions without final-status cues.
        if STATE.search(s) or (re.search(r'\b(?:final|definitive)\b',question,re.I) and not FINAL.search(s)):
            blocked.append(c['id']);continue
        for m in matches:found.setdefault(norm(m.group()),[]).append((c,m.group()))
    if len(found)!=1 or blocked:return None
    c,quote=next(iter(found.values()))[0]
    return {'status':'CANDIDATE_REQUIRES_REVIEW','answer':quote,'evidence_id':c['id'],'evidence':c['evidence'],'method':'unique_typed_literal','model_calls':0,'generated_tokens':0}

def evidence_answer(data,q,live=False,candidates=None,worker=bounded_extract):
    started=time.monotonic(); diagnostics=[]
    if candidates is None:candidates,diagnostics=retrieve(data,q)
    eligible,audit=constrain(q['Question'],candidates)
    out={'id':q['ID'],'status':'UNRESOLVED','answer':None,'model_calls':0,'generated_tokens':0,'candidates':candidates,'diagnostics':diagnostics,'anchor_audit':audit,'test_predictions':0}
    if not eligible:
        out.update(status='ABSTAIN',method='no_eligible_retrieved_evidence',reason='No retrieved passage satisfies all explicit literal constraints; not proof of absence in the full corpus.')
    else:
        t=typed_extract(q['Question'],eligible)
        if t:out.update(t)
        elif live:
            out.update(worker(q,eligible));out['method']='bounded_qwen_extraction'
            if out.get('status')=='CANDIDATE_REQUIRES_REVIEW':
                # Defense in depth; also check worker result against the exact eligible source.
                c=next((c for c in eligible if c['id']==out.get('evidence_id')),None)
                if c is None or out.get('evidence')!=c['evidence'] or not isinstance(out.get('answer'),str) or not out['answer'].strip() or out['answer'] not in c['evidence']['value']:
                    out.update(status='UNRESOLVED',answer=None,error='Evidence contract or literal guard rejected worker output')
        else:out['method']='model_required'
    out['seconds']=round(time.monotonic()-started,4);return out

def solve(data,q,live=False):
    base=deterministic(data,q)
    if base['answer']:return {**base,'route':'deterministic_v2'}
    return {**evidence_answer(data,q,live),'route':'guarded_evidence','baseline_error':base.get('error')}
