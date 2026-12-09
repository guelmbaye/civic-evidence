"""Train-only native adapters. No model, no test content, no answer lookup."""
import csv, json, re, sqlite3, hashlib
from dataclasses import dataclass, asdict
from pathlib import Path
from html.parser import HTMLParser
from gate0 import rows, ods_cell, sha

@dataclass(frozen=True)
class Evidence:
    source_id: str
    original_file: str
    sha256: str
    locator: str
    value: object
    def to_dict(self): return asdict(self)

class TextHTML(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]; self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'): self.hidden+=1
    def handle_endtag(self,tag):
        if tag in ('script','style') and self.hidden: self.hidden-=1
    def handle_data(self,data):
        if not self.hidden and data.strip(): self.parts.append(data.strip())

class Registry:
    def __init__(self, data, question_id):
        self.data=Path(data).resolve(); self.verified=set()
        qs=[q for q in rows(self.data/'Train.csv') if q['ID']==question_id]
        if len(qs)!=1: raise ValueError('Unknown Train question')
        self.allowed=set(json.loads(qs[0]['Source_IDs']))
        manifest=rows(self.data/'SourceManifest.csv')
        self.records={r['Source_ID']:r for r in manifest if r['Source_Set']=='Train' and r['Source_ID'] in self.allowed}
        if set(self.records)!=self.allowed or len({r['Source_ID'] for r in manifest})!=len(manifest): raise ValueError('Invalid manifest or source allowlist')
    def resolve(self,sid):
        if sid not in self.records: raise PermissionError('Source outside Train question scope')
        r=self.records[sid]; p=(self.data/r['File']).resolve()
        if not p.is_relative_to(self.data/'sources') or not p.is_file(): raise ValueError('Invalid source path')
        if sid not in self.verified:
            if p.stat().st_size!=int(r['Bytes']) or sha(p)!=r['SHA256']: raise ValueError('Source integrity mismatch')
            self.verified.add(sid)
        return r,p
    def evidence(self,sid,loc,value):
        r,_=self.resolve(sid); return Evidence(sid,r['Original_File'],r['SHA256'],loc,value)
    def inspect(self,sid):
        r,p=self.resolve(sid); ext=p.suffix.lower(); info={'source_id':sid,'file':r['Original_File'],'format':ext,'bytes':p.stat().st_size}
        if ext=='.csv':
            with p.open(encoding='utf-8-sig',newline='') as f: info['columns']=next(csv.reader(f))
        elif ext=='.ods':
            import zipfile,xml.etree.ElementTree as ET
            from gate0 import T
            with zipfile.ZipFile(p) as z: root=ET.fromstring(z.read('content.xml'))
            info['sheets']=[t.get(T+'name') for t in root.iter(T+'table')]
        elif ext=='.xlsx':
            from openpyxl import load_workbook
            w=load_workbook(p,read_only=True,data_only=True)
            try: info['sheets']=w.sheetnames
            finally: w.close()
        elif ext in ('.gpkg','.sqlite','.db'):
            with self._db(p) as db: info['tables']=[a[0] for a in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        elif ext in ('.geojson','.json'):
            obj=json.loads(p.read_text(encoding='utf-8-sig')); info['root_type']=type(obj).__name__
            if isinstance(obj,dict): info['keys']=list(obj)[:100]
            if isinstance(obj,dict) and obj.get('type')=='FeatureCollection': info['feature_count']=len(obj['features'])
        elif ext in ('.txt','.md','.html','.htm'): info['text_supported']=True
        else: info['unsupported']=True
        return info
    def cell(self,sid,sheet,ref):
        _,p=self.resolve(sid)
        if not re.fullmatch(r'[A-Z]{1,3}[1-9]\d{0,6}',ref): raise ValueError('Invalid cell')
        if p.suffix.lower()=='.ods': value=ods_cell(p,sheet,ref)
        elif p.suffix.lower()=='.xlsx':
            from openpyxl import load_workbook
            w=load_workbook(p,read_only=True,data_only=True)
            try:
                c=w[sheet][ref]; v=c.value
                value={'stored':v if isinstance(v,(int,float,str,bool,type(None))) else str(v),'number_format':getattr(c,'number_format',None),'display':None}
            finally: w.close()
        else: raise ValueError('Not a spreadsheet')
        return self.evidence(sid,f'sheet={sheet}; cell={ref}',value)
    def csv_find(self,sid,column,value,limit=20):
        _,p=self.resolve(sid)
        if p.suffix.lower()!='.csv' or not 1<=limit<=100: raise ValueError('Invalid CSV request')
        out=[]
        with p.open(encoding='utf-8-sig',newline='') as f:
            rd=csv.DictReader(f)
            if column not in (rd.fieldnames or []): raise KeyError(column)
            for i,r in enumerate(rd,2):
                if r[column]==value:
                    out.append(self.evidence(sid,f'CSV record={i-1}; header excluded; {column}={value}',r))
                    if len(out)>=limit: break
        return out
    def features(self,sid,field,value,limit=20):
        _,p=self.resolve(sid)
        if p.suffix.lower()!='.geojson' or not 1<=limit<=100: raise ValueError('Invalid GeoJSON request')
        obj=json.loads(p.read_text(encoding='utf-8-sig'))
        if obj.get('type')!='FeatureCollection': raise ValueError('Not a FeatureCollection')
        out=[]
        for i,f in enumerate(obj['features']):
            if f.get('properties',{}).get(field)==value and field in f.get('properties',{}):
                out.append(self.evidence(sid,f'features[{i}]; properties.{field}={value}',f))
                if len(out)>=limit: break
        return out
    def _db(self,p): return sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
    def db_find(self,sid,table,column,value,fields,limit=20):
        _,p=self.resolve(sid)
        if p.suffix.lower() not in ('.gpkg','.sqlite','.db') or not fields or not 1<=limit<=100: raise ValueError('Invalid database request')
        def ident(v):
            if not isinstance(v,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',v): raise ValueError('Invalid identifier')
            return '"'+v+'"'
        with self._db(p) as db:
            db.execute('PRAGMA query_only=ON')
            cols={r[1] for r in db.execute('PRAGMA table_info('+ident(table)+')')}
            if not set([column,*fields])<=cols: raise KeyError('Unknown columns')
            sql='SELECT '+','.join(map(ident,fields))+' FROM '+ident(table)+' WHERE '+ident(column)+'=? ORDER BY '+','.join(map(ident,fields))+' LIMIT ?'
            result=db.execute(sql,(value,limit)).fetchall()
        return [self.evidence(sid,f'table={table}; {column}={value}; fields={",".join(fields)}',dict(zip(fields,[x.hex() if isinstance(x,bytes) else x for x in row]))) for row in result]
    def text_lines(self,sid,start=1,count=20):
        _,p=self.resolve(sid)
        if start<1 or not 1<=count<=100: raise ValueError('Invalid line window')
        if p.suffix.lower() in ('.txt','.md'): lines=p.read_text(encoding='utf-8-sig').splitlines(); kind='line'
        elif p.suffix.lower() in ('.html','.htm'):
            parser=TextHTML(); parser.feed(p.read_text(encoding='utf-8-sig')); lines=parser.parts; kind='HTML text segment (extracted)'
        else: raise ValueError('Not a text source')
        return [self.evidence(sid,f'{kind} {i}',v) for i,v in enumerate(lines[start-1:start-1+count],start)]
