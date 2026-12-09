"""Inference-only engine; immutable Train adapters reused through an explicit scoped registry.
No reference answer fields, no training, no Test-specific rules. Bounded lexical fallback.
"""
import json, re, math, time, sqlite3, zipfile
from collections import Counter
from pathlib import Path
from contextlib import closing
from native_sources import Registry
from gate0 import rows, sha
from compiled_solver import years, Unsupported
from compiled_solver_v2 import Compiler
from question_planner import Session
from table_intelligence import Workbook
from extended_evidence import (extract, spans, words, MAX_FILE, MAX_PASSAGES,
                               MAX_CANDIDATES)
from grounded_evidence import constrain, evidence_answer
from structured_lookup import lookup as structured_lookup
from universal_numeric import lookup as numeric_lookup
from universal_formats import raster_lookup,ocr_pdf,enabled

PUBLIC=('ID','Domain','Question','Context','Source_IDs')
SPLITS=('Train','Test')
MAX_TOTAL_PASSAGES=30000
MAX_DB_ROWS=10000

def questions(data,split):
    if split not in SPLITS:raise ValueError('Explicit Train/Test split required')
    result=[]; seen=set()
    for r in rows(Path(data)/(split+'.csv')):
        q={k:r[k] for k in PUBLIC}
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',q['ID']) or q['ID'] in seen:raise ValueError('Invalid or duplicate question ID')
        seen.add(q['ID']);result.append(q)
    if not result:raise ValueError('Empty question set')
    return result

class ScopedRegistry(Registry):
    def __init__(self,data,q,split):
        self.data=Path(data).resolve(); self.verified=set()
        # Canonical input comes from the selected split, not from caller-supplied sources.
        canonical=[x for x in questions(data,split) if x['ID']==q['ID']]
        if len(canonical)!=1 or canonical[0]!={k:q[k] for k in PUBLIC}:raise PermissionError('Question differs from canonical split input')
        allowed=json.loads(q['Source_IDs'])
        if not isinstance(allowed,list) or not allowed or any(not isinstance(s,str) or not s for s in allowed) or len(set(allowed))!=len(allowed):raise ValueError('Invalid source allowlist')
        self.allowed=set(allowed);manifest=rows(self.data/'SourceManifest.csv')
        if len({r['Source_ID'] for r in manifest})!=len(manifest):raise ValueError('Duplicate manifest ID')
        self.records={r['Source_ID']:r for r in manifest if r['Source_Set']==split and r['Source_ID'] in self.allowed}
        if set(self.records)!=self.allowed:raise PermissionError('Source split/scope mismatch')
    def resolve(self,sid):
        if sid not in self.records:raise PermissionError('Source outside question scope')
        r,p=super().resolve(sid)
        # The actual format must match the declared original filename.
        if p.suffix.lower()!=Path(r['Original_File']).suffix.lower():raise ValueError('Source extension mismatch')
        return r,p

class ScopedCompiler(Compiler):
    def __init__(self,reg,q):
        self.q=q['Question'];self.text=self.q.casefold();self.years=years(self.q)
        self.s=Session(reg,q['Context']);self.catalog=self.s.catalog();self.family=None

def deterministic(reg,q):
    c=None;answer=None;error=None
    try:
        c=ScopedCompiler(reg,q)
        fn={'transport':c.transport,'urban_greenery':c.greenery,'buildings_energy':c.energy}.get(q['Domain'])
        if fn is None:raise Unsupported('Unsupported domain')
        answer=fn()
    except Exception as exc:error=f'{type(exc).__name__}: {exc}'
    return {'status':'GENERATED_REQUIRES_REVIEW' if answer else 'UNRESOLVED','family':c.family if c else None,'answer':answer,'error':error,'ledger':c.s.ledger if c else {},'final':c.s.final if c else None,'trace':c.s.trace if c else [],'model_calls':0,'generated_tokens':0}

def workbook_records(reg,sid,q):
    _,p=reg.resolve(sid)
    with zipfile.ZipFile(p) as z:
        if sum(i.file_size for i in z.infolist())>64*1024*1024:raise ValueError('Workbook expanded size exceeds budget')
    w=Workbook(reg,sid,max_rows=20000,max_cols=256,max_cells=150000)
    mode='display' if 'visibly formatted' in q['Context'].lower() else 'stored' if 'stored numeric' in q['Context'].lower() else 'unspecified'
    for name,sh in w.sheets.items():
        for r,cells in sorted(sh.byrow.items()):
            parts=[]
            for c in cells:
                # No guessed number formatting. In a display-only context omit unavailable display cells.
                if mode=='display':v=c.display
                elif mode=='stored':v=c.stored if c.stored is not None else c.display
                else:v=c.label
                if v is not None and str(v).strip():parts.append(f'{c.ref}: {v}')
            if parts:
                yield f'sheet={name}; row={r}; cells={",".join(c.ref for c in cells)}; value_mode={mode}',f'{name} | '+'; '.join(parts)

def ident(v):return '"'+v.replace('"','""')+'"'

def database_records(reg,sid):
    _,p=reg.resolve(sid)
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
        tables=db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        for table,sql in tables:
            if table.lower().startswith(('sqlite_','gpkg_','rtree_')) or not sql or re.search(r'CREATE\s+VIRTUAL\s+TABLE',sql,re.I):continue
            columns=db.execute('PRAGMA table_info('+ident(table)+')').fetchall()
            keys=[c[1] for c in sorted(columns,key=lambda c:c[5]) if c[5]]
            # Require a stable primary key or an accessible rowid. Never index geometry blobs.
            cols=[c[1] for c in columns if not re.search(r'BLOB|GEOMETRY|POINT|POLYGON|LINESTRING',c[2] or '',re.I)]
            if not cols:continue
            if not keys:
                if any(c[1].lower() in ('rowid','_rowid_','oid') for c in columns):continue
                fields=['rowid']+[ident(x) for x in cols]; labels=['rowid']+cols; order='rowid';keys=['rowid']
            else:
                if not set(keys)<=set(cols):continue
                fields=[ident(x) for x in cols];labels=cols;order=','.join(ident(x) for x in keys)
            sql='SELECT '+','.join(fields)+' FROM '+ident(table)+' ORDER BY '+order+' LIMIT ?'
            for rec in db.execute(sql,(MAX_DB_ROWS+1,)):
                vals=dict(zip(labels,rec));dbkeys={k:vals[k] for k in keys}
                if any(v is None or isinstance(v,bytes) for v in dbkeys.values()):continue
                text='; '.join(f'{k}: {v}' for k,v in vals.items() if v is not None and not isinstance(v,bytes))
                if text:yield 'table='+table+'; key='+json.dumps(dbkeys,ensure_ascii=False,sort_keys=True),text

def extra_extract(reg,sid,q):
    _,p=reg.resolve(sid)
    if p.stat().st_size>MAX_FILE:return [],'file_size_limit'
    if p.suffix.lower() in ('.ods','.xlsx'):gen=workbook_records(reg,sid,q)
    elif p.suffix.lower() in ('.gpkg','.sqlite','.db'):gen=database_records(reg,sid)
    else:
        out,status=extract(reg,sid)
        if p.suffix.lower()=='.pdf' and enabled('OCR'):
            try:
                more,ocr_status=ocr_pdf(reg,sid);return (out+more)[:MAX_PASSAGES],status+'; '+ocr_status
            except Exception as e:return out,status+'; OCR error: '+type(e).__name__+': '+str(e)
        return out,status
    out=[]
    with closing(gen):
        for i,(loc,s) in enumerate(gen):
            if i>=MAX_DB_ROWS:return out,'record_limit'
            for j,span in enumerate(spans(s),1):
                if len(out)>=MAX_PASSAGES:return out,'passage_limit'
                out.append(reg.evidence(sid,f'{loc}; span={j}',span).to_dict())
    return out,'ok' if out else 'no_extractable_text'

def retrieve(reg,q):
    docs=[]; diagnostics=[]
    for sid in sorted(reg.records):
        try:
            ps,status=extra_extract(reg,sid,q)
            left=MAX_TOTAL_PASSAGES-len(docs)
            if len(ps)>left:ps=ps[:left];status='global_passage_limit'
            docs.extend(ps);diagnostics.append({'source_id':sid,'status':status,'passages':len(ps)})
        except Exception as e:diagnostics.append({'source_id':sid,'status':'error','error':f'{type(e).__name__}: {e}'})
    query=set(words(q['Question'])); counts=[Counter(words(e['value'])) for e in docs];n=len(counts)
    avg=sum(sum(d.values()) for d in counts)/max(n,1) or 1
    df=Counter(w for d in counts for w in d if w in query);scored=[]
    for i,d in enumerate(counts):
        score=sum(math.log(1+(n-df[w]+.5)/(df[w]+.5))*d[w]*2.2/(d[w]+1.2*(.25+.75*sum(d.values())/avg)) for w in sorted(query) if d[w])
        if score>0:scored.append((score,i))
    # Apply literal eligibility before top-k, so a high-ranked distractor cannot crowd out eligible evidence.
    ranked=[];seen=set()
    for score,i in sorted(scored,key=lambda t:(-t[0],t[1])):
        e=docs[i];key=(e['source_id'],e['value'])
        if key in seen:continue
        c={'id':'E'+str(len(ranked)+1),'score':round(score,6),'evidence':e}
        if not constrain(q['Question'],[c])[0]:continue
        seen.add(key);ranked.append(c)
        if len(ranked)>=MAX_CANDIDATES:break
    return ranked,diagnostics

def solve(data,q,split='Train',live=False):
    t=time.monotonic();reg=ScopedRegistry(data,q,split)
    numeric=numeric_lookup(reg,q)
    raster=raster_lookup(reg,q) if numeric is None else None
    if numeric is not None:
        out={**numeric,'route':'universal_numeric'}
    elif raster is not None:
        out={**raster,'route':'universal_raster'}
    else:
        out=None
    b=deterministic(reg,q) if out is None else None
    if out is not None:pass
    elif b['answer']:out={**b,'route':'deterministic_v2'}
    else:
        structured=structured_lookup(reg,q)
        if structured is not None:
            out={**structured,'route':'structured_lookup','baseline_error':b['error']}
        else:
            c,diag=retrieve(reg,q)
            out=evidence_answer(data,q,live,candidates=c);out.update(route='extended_grounded',diagnostics=diag,baseline_error=b['error'])
    # An extractive candidate is not an entailment proof; retain full review trace.
    out.update(id=q['ID'],domain=q['Domain'],seconds=round(time.monotonic()-t,4),split=split)
    out.pop('test_predictions',None)
    return out
