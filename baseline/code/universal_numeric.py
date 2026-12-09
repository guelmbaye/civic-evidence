"""Bounded exact-schema arithmetic over one complete rectangular relation.
No Test-specific rules, guessing of units, arbitrary SQL or model-generated code.
"""
import csv,json,re,sqlite3,zipfile
from decimal import Decimal,InvalidOperation,localcontext,ROUND_HALF_UP
from contextlib import closing
from table_intelligence import Workbook,norm
from extended_evidence import reject_duplicate,MAX_FILE

MAX_ROWS=20000
MAX_PROOF=100
MAX_COLS=128
CONTEXTS={'','use stored numeric values.'}
F=r'[\w -]+?(?:\s*\([\w /²³%.-]+\))?'
YEAR=r'(?:19|20)\d{2}'
OPS={'total':'sum','sum':'sum','average':'mean','mean':'mean','minimum':'min','maximum':'max'}

def header(s):return ' '.join(norm(s).replace('_',' ').split())

def parse(q):
    if norm(q['Context']) not in CONTEXTS:return None
    text=q['Question'].strip().rstrip('?.').strip()
    # Explicit named equality filters. No fuzzy join, implicit hierarchy, or arbitrary code.
    filters=[]
    m=re.fullmatch(r'(.+?) where (.+)',text,re.I)
    if m:
        text,clause=m.groups()
        for f in re.split(r'\s+and\s+',clause,flags=re.I):
            x=re.fullmatch(r'([\w -]{1,50}?)\s*(?:=|\bis\b)\s*(?:"([^"\r\n]{1,100})"|([^"\r\n=<>!]{1,100}))',f,re.I)
            if not x:return None
            k,a,b=x.groups();v=(a if a is not None else b).strip()
            if not v or re.search(r'\b(?:or|not|between|greater|less)\b',v,re.I):return None
            filters.append([header(k),norm(v)])
    else:
        m=re.fullmatch(r'(.+?) in ('+YEAR+r')',text,re.I)
        # Temporal comparison has its own explicit endpoints.
        if m and not re.search(r'\bfrom\b',m[1],re.I):text=m[1];filters=[['year',m[2]]]
    if len(filters)>4 or len({k for k,v in filters})!=len(filters):return None
    m=re.fullmatch(r'(?:what (?:is|was) the |calculate the |give the )('+ '|'.join(OPS)+r') (?:of )?('+F+r')',text,re.I)
    if m:op=OPS[m[1].lower()];raw_field=m[2];field=header(raw_field);periods=None
    elif re.fullmatch(r'how many (?:records|rows)(?: are there)?',text,re.I):op='count';raw_field=None;field=None;periods=None
    elif (m:=re.fullmatch(r'(?:what (?:is|was) the |give the )?(percentage change|absolute change|difference) in ('+F+r') from ('+YEAR+r') to ('+YEAR+r')',text,re.I)):
        op='percent_change' if m[1].lower()=='percentage change' else 'delta';raw_field=m[2];field=header(raw_field);periods=[m[3],m[4]]
        if periods[0]==periods[1] or any(k=='year' for k,v in filters):return None
    elif (m:=re.fullmatch(r'(?:what (?:is|was) the |give the )('+F+r')',text,re.I)) and filters and re.search(r'\([\w /²³%.-]+\)$',m[1]):
        op='lookup';raw_field=m[1];field=header(raw_field);periods=None
    else:return None
    if field and (len(field)>80 or re.search(r'\b(?:and|or|not|each|per|latest|first|last|top)\b',field)):return None
    return {'op':op,'field':field,'filters':filters,'periods':periods,'requested_unit':unit_from(raw_field)}

def cleannum(v):
    if isinstance(v,bool) or v is None:raise ValueError('Missing or nonnumeric operand')
    s=str(v).strip()
    if len(s)>64 or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,2})?',s):raise ValueError('Unverified numeric format')
    n=Decimal(s)
    if not n.is_finite() or n.adjusted()>18 or n.adjusted()<-18:raise ValueError('Numeric magnitude outside budget')
    return n

def unit_from(field):
    if field is None:return ''
    m=re.search(r'\(([^()]+)\)$',field)
    return m[1] if m else ''

def number_text(v):
    v=format(v,'f');return (v.rstrip('0').rstrip('.') if '.' in v else v) or '0'

def calculate(plan,operands):
    op=plan['op']
    if not operands or len(operands)>MAX_PROOF:raise ValueError('No complete bounded proof')
    if op=='count':return str(len(operands))+(' record' if len(operands)==1 else ' records')
    vals=[cleannum(x['number']) for x in operands]
    with localcontext() as ctx:
        ctx.prec=64
        if op=='lookup' and len(vals)==1:n=vals[0]
        elif op=='sum':n=sum(vals,Decimal(0))
        elif op=='mean':n=(sum(vals,Decimal(0))/len(vals)).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
        elif op=='max':n=max(vals)
        elif op=='min':n=min(vals)
        elif op in ('delta','percent_change') and len(vals)==2:
            n=vals[1]-vals[0]
            if op=='percent_change':
                if vals[0]==0:raise ValueError('Zero baseline')
                n=(n/vals[0]*100).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)
        else:raise ValueError('Ambiguous operand cardinality')
    u='%' if op=='percent_change' else operands[0]['unit']
    return number_text(n)+(' '+u if u else '')

def schema(cols):
    if not cols or len(cols)>MAX_COLS or any(not isinstance(c,str) or not c.strip() for c in cols):raise ValueError('Invalid headers')
    names=[header(c) for c in cols]
    if len(names)!=len(set(names)):raise ValueError('Duplicate headers')
    return names

def relations(reg,sid):
    _,p=reg.resolve(sid);ext=p.suffix.lower()
    if p.stat().st_size>MAX_FILE:raise ValueError('File exceeds scan budget')
    if ext=='.csv':
        with p.open(encoding='utf-8-sig',newline='') as f:
            rd=csv.reader(f);cols=next(rd,[])
            yield cols,[(f'CSV record={i}; header excluded',r) for i,r in bounded(rd)]
    elif ext in ('.json','.geojson'):
        obj=json.loads(p.read_text(encoding='utf-8-sig'),object_pairs_hook=reject_duplicate,parse_float=Decimal)
        if isinstance(obj,list):arr=obj;path='$';props=False
        elif isinstance(obj,dict) and obj.get('type')=='FeatureCollection' and isinstance(obj.get('features'),list):arr=obj['features'];path='$.features';props=True
        elif isinstance(obj,dict) and len([k for k,v in obj.items() if isinstance(v,list)])==1:
            k=next(k for k,v in obj.items() if isinstance(v,list));arr=obj[k];path='$['+json.dumps(k)+']';props=False
        else:raise ValueError('No unique flat record collection')
        recs=[];cols=None
        for i,row in bounded(arr):
            if props:
                if not isinstance(row,dict):raise ValueError('Invalid Feature')
                row=row.get('properties')
            if not isinstance(row,dict) or any(isinstance(x,(list,dict)) for x in row.values()):raise ValueError('Not flat scalar records')
            if cols is None:cols=list(row)
            if set(cols)!=set(row):raise ValueError('Nonrectangular JSON records')
            recs.append((f'{path}[{i-1}]'+('.properties' if props else ''),[row[k] for k in cols]))
        if cols:yield cols,recs
    elif ext in ('.xlsx','.ods'):
        with zipfile.ZipFile(p) as z:
            if sum(x.file_size for x in z.infolist())>64*1024*1024:raise ValueError('Workbook expanded size')
        w=Workbook(reg,sid,max_rows=MAX_ROWS,max_cols=MAX_COLS,max_cells=150000)
        for name,sh in w.sheets.items():
            if not sh.byrow:continue
            first=min(sh.byrow);h=sh.row(first);cols=[c.label for c in h];idx=[c.col for c in h]
            if not all(isinstance(c,str) for c in cols) or idx!=list(range(min(idx),max(idx)+1)):continue
            recs=[]
            for rr in sorted(sh.byrow):
                if rr==first:continue
                cells=sh.row(rr)
                if any(c.col not in idx for c in cells):raise ValueError('Ragged workbook')
                vals=[];refs=[]
                for col in idx:
                    c=sh.cells.get((rr,col));refs.append(c.ref if c else '-')
                    if not c:vals.append(None)
                    elif c.stored is not None:vals.append({'stored':c.stored,'display':c.display,'format':c.number_format,'ext':ext})
                    else:vals.append(c.display)
                recs.append((f'sheet={name}; header cells='+','.join(c.ref for c in h)+'; record cells='+','.join(refs),vals))
            yield cols,recs
    elif ext in ('.sqlite','.db','.gpkg'):
        esc=lambda s:'"'+s.replace('"','""')+'"'
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
            for t,ddl in db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
                if t.lower().startswith(('sqlite_','gpkg_','rtree_')) or not ddl or re.search(r'CREATE\s+VIRTUAL\s+TABLE',ddl,re.I):continue
                meta=db.execute('PRAGMA table_info('+esc(t)+')').fetchall();cols=[x[1] for x in meta if not re.search(r'BLOB|GEOMETRY|POINT|POLYGON|LINESTRING',x[2] or '',re.I)]
                keys=[x[1] for x in sorted(meta,key=lambda x:x[5]) if x[5]]
                if not cols:continue
                if keys and not set(keys)<=set(cols):continue
                if not keys:
                    if any(x[1].lower() in ('rowid','_rowid_','oid') for x in meta):continue
                    keys=['rowid'];cols=['rowid']+cols
                sql='SELECT '+','.join(map(esc,cols))+' FROM '+esc(t)+' ORDER BY '+','.join(map(esc,keys))+' LIMIT ?'
                recs=[];seen=set()
                for i,r in bounded(db.execute(sql,(MAX_ROWS+1,))):
                    key={k:r[cols.index(k)] for k in keys}
                    if any(v is None or isinstance(v,bytes) for v in key.values()):raise ValueError('No stable row key')
                    loc='table='+t+'; key='+json.dumps(key,ensure_ascii=False,sort_keys=True)
                    if loc in seen:raise ValueError('Duplicate row key')
                    seen.add(loc);recs.append((loc,list(r)))
                yield cols,recs

def bounded(seq):
    for i,x in enumerate(seq,1):
        if i>MAX_ROWS:raise ValueError('Incomplete scan: row limit')
        yield i,x

def scalar(v,stored):
    if not isinstance(v,dict):return v
    s=v['stored'];d=v['display'];fmt=v['format'];ext=v['ext']
    if stored:return s
    if ext=='.xlsx':
        if isinstance(s,str):return s
        if fmt=='General':return s
        raise ValueError('Explicit stored mode needed for formatted numeric cells')
    if d is not None and norm(d)==norm(s):return s
    try:
        if cleannum(s)==cleannum(d):return s
    except ValueError:pass
    raise ValueError('ODS displayed/stored value mismatch')

def lookup(reg,q):
    plan=parse(q)
    if not plan or len(reg.records)!=1:return None
    sid=next(iter(reg.records));stored=norm(q['Context'])=='use stored numeric values.'; matches=[]
    base={'status':'UNRESOLVED','answer':None,'model_calls':0,'generated_tokens':0,'method':'exact_schema_calculation','plan':plan}
    try:
        with closing(relations(reg,sid)) as gen:
            for cols,recs in gen:
                names=schema(cols);needed={k for k,v in plan['filters']}|({'year'} if plan['periods'] else set())|({plan['field']} if plan['field'] else set())
                if not needed<=set(names):continue
                if any(len(r)!=len(cols) for _,r in recs):raise ValueError('Nonrectangular relation')
                matches.append((cols,names,recs))
        if not matches:return None
        if len(matches)!=1:raise ValueError('Ambiguous relation')
        cols,names,recs=matches[0];idx={n:i for i,n in enumerate(names)}; operands=[]
        for loc,row in recs:
            conditions={k:scalar(row[idx[k]],stored) for k,v in plan['filters']}
            if any(v is None or norm(v)=='' for v in conditions.values()):raise ValueError('Missing filter field')
            if any(norm(conditions[k])!=v for k,v in plan['filters']):continue
            period=norm(scalar(row[idx['year']],stored)) if plan['periods'] else None
            if plan['periods'] and not re.fullmatch(r'(?:19|20)\d{2}',period or ''):raise ValueError('Invalid period')
            if plan['periods'] and period not in plan['periods']:continue
            field=plan['field'];cell=row[idx[field]] if field else None
            if field and unit_from(field)=='%' and isinstance(cell,dict) and (cell['ext']=='.ods' or '%' in (cell['format'] or '')):raise ValueError('Percentage display semantics ambiguous')
            raw=scalar(cell,stored) if field else None
            val=str(cleannum(raw)) if field else None
            original_col=cols[idx[field]] if field else None
            # Preserve exact source header and unit capitalization, e.g. MW vs mW.
            m=re.search(r'\(([^()]+)\)$',original_col or '');u=m[1] if m else ''
            if u!=plan['requested_unit']:raise ValueError('Unit capitalization or identity mismatch')
            payload={'filters':{k:str(v) for k,v in conditions.items()},'period':period,'field':original_col,'number':val,'unit':u}
            ev=reg.evidence(sid,loc,json.dumps(payload,ensure_ascii=False,sort_keys=True)).to_dict()
            operands.append({'number':val,'unit':u,'period':period,'evidence':ev})
            if len(operands)>MAX_PROOF:raise ValueError('Proof row limit')
        if plan['periods']:
            if sorted(x['period'] for x in operands)!=sorted(plan['periods']):raise ValueError('Missing or duplicate period record')
            operands.sort(key=lambda x:plan['periods'].index(x['period']))
        answer=calculate(plan,operands)
        return {**base,'status':'GENERATED_REQUIRES_REVIEW','answer':answer,'operands':operands,'scanned_rows':len(recs),'reason':'complete_exact_relation'}
    except (ValueError,LookupError,InvalidOperation,sqlite3.Error,OSError,csv.Error,TypeError) as e:
        return {**base,'reason':str(e)}

def validate(q,r):
    plan=parse(q)
    if plan is None or plan!=r.get('plan') or r.get('method')!='exact_schema_calculation':raise ValueError('Calculation plan mismatch')
    operands=r['operands'];locs=set()
    for x in operands:
        e=x['evidence'];key=(e['source_id'],e['locator'])
        if key in locs:raise ValueError('Duplicate proof row')
        locs.add(key);v=json.loads(e['value'],object_pairs_hook=reject_duplicate)
        if (v['number'],v['unit'],v['period'])!=(x['number'],x['unit'],x['period']):raise ValueError('Operand/evidence mismatch')
        if {k:norm(y) for k,y in v['filters'].items()}!=dict(plan['filters']):raise ValueError('Proof filter mismatch')
        if plan['field'] and (header(v['field'])!=plan['field'] or v['unit']!=plan['requested_unit'] or v['unit']!=unit_from(v['field'])):raise ValueError('Proof field/unit mismatch')
    if plan['periods'] and [x['period'] for x in operands]!=plan['periods']:raise ValueError('Proof direction mismatch')
    if r.get('status')!='GENERATED_REQUIRES_REVIEW' or r.get('answer')!=calculate(plan,operands):raise ValueError('Calculated answer mismatch')
    return operands
