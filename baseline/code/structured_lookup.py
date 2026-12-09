"""Conservative exact-record field retrieval, not a general table reasoner.
No question IDs, source filenames, expected results or model calls.
"""
import csv, re, sqlite3, zipfile
from pathlib import Path
from contextlib import closing
from table_intelligence import Workbook,norm
from extended_evidence import MAX_FILE

# Narrow, single-field question with explicit record key and single year.
KEY_PATTERN=r'([a-z][a-z0-9]*(?:[-/][a-z0-9]+)*)'
FIELD_PATTERN=r'([a-z][a-z _-]{0,46}?)'
YEAR_PATTERN=r'((?:19|20)\d{2})'
QUERIES=[re.compile(p,re.I) for p in (
    rf'^(?:what|which) (?:is |was |were )?(?:the )?{FIELD_PATTERN} (?:was |were |is )?recorded for {KEY_PATTERN} in {YEAR_PATTERN}\?$',
    rf'^what (?:is|was) the {FIELD_PATTERN} (?:of|for) {KEY_PATTERN} in {YEAR_PATTERN}\?$',
    rf'^give the {FIELD_PATTERN} (?:of|for) {KEY_PATTERN} in {YEAR_PATTERN}\.?$',
)]
KEYS={'id','identifier','reference','asset','asset id','route','route id','record id','tree id','building id','code','equipment id'}
YEARS={'year','calendar year','record year'}
ALIASES={'status':{'status','state'},'state':{'status','state'}}
MAX_ROWS=10000
CONTEXTS={'','use visibly formatted values.','use stored numeric values.'}

def header(v):return norm(v).replace('_',' ').replace('-',' ')

def parse(q):
    if norm(q['Context']) not in CONTEXTS:return None
    m=next((match for rx in QUERIES if (match:=rx.fullmatch(q['Question'].strip()))),None)
    if not m:return None
    field,ident,year=m.groups(); field=header(field)
    if not re.search(r'\d',ident):return None
    if len(field.split())>4 or set(field.split())&{'and','or','not','latest','first','last','previous','next','average','total','difference'}:return None
    return field,norm(ident),year

def indices(columns,field):
    normalized=[header(v) for v in columns]
    if len(set(normalized))!=len(normalized) or any(not h for h in normalized):return None
    def pos(names):return [i for i,n in enumerate(normalized) if n in names]
    k,y,v=pos(KEYS),pos(YEARS),pos(ALIASES.get(field,{field}))
    if len(k)==len(y)==len(v)==1 and len({k[0],y[0],v[0]})==3:return k[0],y[0],v[0]
    return None

def lookup(reg,q):
    parsed=parse(q)
    # Multiple sources may contain competing versions: defer to wider evidence path.
    if not parsed or len(reg.records)!=1:return None
    field,ident,year=parsed; sid=next(iter(reg.records)); _,p=reg.resolve(sid)
    ext=p.suffix.lower(); hits=[]; schema_count=0
    if p.stat().st_size>MAX_FILE:return None
    def scan(columns,records):
        nonlocal schema_count
        idx=indices(columns,field)
        if idx is None:return
        schema_count+=1;k,y,v=idx
        for vals,loc in records:
            if len(vals)!=len(columns):raise ValueError('Nonrectangular structured record')
            if norm(vals[k])!=ident or norm(vals[y])!=year:continue
            # Text fields only; no guessed formatting or unit conversions.
            text=vals[v]
            valid=isinstance(text,str) and bool(text.strip()) and len(text)<=500 and '\n' not in text and '\r' not in text and norm(text) not in {'n/a','na','null','none','[z]','[x]','[c]','[low]','unknown','-'} and bool(re.search('[A-Za-z]',text))
            evidence=reg.evidence(sid,loc+'; key field='+str(columns[k])+'; period field='+str(columns[y])+'; answer field='+str(columns[v]),'; '.join(f'{h}: {a}' for h,a in zip(columns,vals) if a is not None)).to_dict()
            hits.append((text if valid else None,evidence))
    try:
        if ext in ('.ods','.xlsx'):
            with zipfile.ZipFile(p) as z:
                if sum(i.file_size for i in z.infolist())>64*1024*1024:return None
            w=Workbook(reg,sid,max_rows=MAX_ROWS,max_cols=128,max_cells=150000)
            for name,sh in w.sheets.items():
                if not sh.byrow:continue
                first=min(sh.byrow);hc=sh.row(first)
                if len(hc)<3 or any(not isinstance(c.label,str) for c in hc):continue
                cols=[c.col for c in hc]; headers=[c.label for c in hc]
                if cols!=list(range(min(cols),max(cols)+1)):continue
                idx=indices(headers,field)
                if idx is None:continue
                k,y,v=idx
                def records():
                    for rr in sorted(sh.byrow):
                        if rr<=first:continue
                        cells=sh.row(rr)
                        if any(c.col not in cols for c in cells):raise ValueError('Ragged workbook')
                        found=[sh.cells.get((rr,col)) for col in cols]
                        vals=[c.label if c else None for c in found]
                        # Explicitly preserve displayed labels for ODS; text XLSX labels are available.
                        if not found[k] or not found[y]:raise ValueError('Missing row key/period')
                        # The answer cell must be real text, not numeric with a textual format.
                        cell=found[v]
                        if cell and cell.stored is not None and not isinstance(cell.stored,str):vals[v]=None
                        if cell and ext=='.ods' and cell.stored is not None:vals[v]=None
                        loc=f'sheet={name}; header cells={hc[k].ref},{hc[y].ref},{hc[v].ref}; record cells='+','.join(c.ref for c in found if c)
                        yield vals,loc
                scan(headers,records())
        elif ext=='.csv':
            with p.open(encoding='utf-8-sig',newline='') as f:
                rd=csv.reader(f);cols=next(rd,[])
                def records():
                    for i,rec in enumerate(rd,1):
                        if i>MAX_ROWS:raise ValueError('Record scan budget')
                        yield rec,f'CSV record={i}; header excluded'
                scan(cols,records())
        elif ext in ('.sqlite','.db','.gpkg'):
            esc=lambda x:'"'+x.replace('"','""')+'"'
            with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
                db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
                for table,d in db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
                    if table.lower().startswith(('sqlite_','gpkg_','rtree_')) or not d or re.search(r'CREATE\s+VIRTUAL\s+TABLE',d,re.I):continue
                    meta=db.execute('PRAGMA table_info('+esc(table)+')').fetchall()
                    cols=[c[1] for c in meta];idx=indices(cols,field)
                    if idx is None:continue
                    k,y,v=idx; selected=[cols[i] for i in idx]
                    if any(re.search(r'BLOB|GEOMETRY|POINT|POLYGON|LINESTRING',meta[i][2] or '',re.I) for i in idx):continue
                    def records():
                        sql='SELECT '+','.join(map(esc,selected))+' FROM '+esc(table)+' WHERE lower(CAST('+esc(cols[k])+' AS TEXT))=? AND CAST('+esc(cols[y])+' AS TEXT)=? LIMIT 2'
                        for rec in db.execute(sql,(ident,year)):
                            yield list(rec),f'table={table}; record match {selected[0]}={rec[0]}, {selected[1]}={rec[1]}'
                    scan(selected,records())
        else:return None
    except (ValueError,KeyError,LookupError,sqlite3.Error,csv.Error,OSError):
        return None
    if not schema_count:return None
    # Do not fall through to the LLM when a supported profile provides duplicate/conflicting records.
    base={'answer':None,'status':'UNRESOLVED','model_calls':0,'generated_tokens':0,'method':'structured_field_lookup','matched_records':len(hits)}
    if len(hits)!=1 or hits[0][0] is None:return {**base,'reason':'no_unique_nonmissing_text_value'}
    answer,evidence=hits[0]
    return {**base,'status':'CANDIDATE_REQUIRES_REVIEW','answer':answer,'evidence':evidence,'reason':'unique_exact_record_field'}
