"""Train-scoped native table discovery. No reference answers or fixed cell addresses."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re, unicodedata, zipfile
from xml.etree import ElementTree as ET
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from gate0 import T,X,O

class Ambiguous(ValueError): pass
class NotFound(LookupError): pass

def norm(v):
    return ' '.join(unicodedata.normalize('NFKC',re.sub(r'\[note\s+\d+\]','',str(v),flags=re.I)).casefold().split())
@dataclass(frozen=True)
class Cell:
    row:int; col:int; display:object; stored:object; number_format:object=None
    @property
    def label(self): return self.display if self.display is not None else self.stored
    @property
    def ref(self): return f'{get_column_letter(self.col)}{self.row}'
    def value(self): return {'display':self.display,'stored':self.stored,'number_format':self.number_format}

class Sheet:
    def __init__(self,name, cells):
        self.name=name; self.cells=cells; self.byrow={}
        for c in cells.values():self.byrow.setdefault(c.row,[]).append(c)
        for a in self.byrow.values():a.sort(key=lambda c:c.col)
    def row(self,n): return self.byrow.get(n,[])
    def labels(self, label): return [c for c in self.cells.values() if norm(c.label)==norm(label)]
    def get(self,r,c):
        try:return self.cells[r,c]
        except KeyError:raise NotFound(f'Empty cell at row {r}, column {c}')

class Workbook:
    def __init__(self,registry,sid,max_rows=20000,max_cols=512,max_cells=500000):
        self.registry=registry;self.sid=sid; _,p=registry.resolve(sid);self.sheets={}; count=0
        def put(cells,c):
            nonlocal count
            if c.row>max_rows or c.col>max_cols:raise ValueError('Nonempty cell exceeds scan bounds')
            count+=1
            if count>max_cells:raise ValueError('Workbook exceeds cell budget')
            cells[c.row,c.col]=c
        if p.suffix.lower()=='.ods':
            with zipfile.ZipFile(p) as z: root=ET.fromstring(z.read('content.xml'))
            for tab in root.iter(T+'table'):
                name=tab.get(T+'name'); cells={};r=1
                for row in tab.iter(T+'table-row'):
                    n=int(row.get(T+'number-rows-repeated','1'));col=1; items=[]
                    for c in row:
                        if c.tag not in (T+'table-cell',T+'covered-table-cell'):continue
                        k=int(c.get(T+'number-columns-repeated','1')); d=' '.join(''.join(x.itertext()) for x in c.iter(X+'p'));s=c.get(O+'value')
                        if d or s is not None:items.append((col,k,d,s))
                        col+=k
                    if items:
                        if r+n-1>max_rows:raise ValueError('Nonempty repeated row exceeds bounds')
                        for start,k,d,s in items:
                            if start+k-1>max_cols:raise ValueError('Nonempty repeated column exceeds bounds')
                            for rr in range(r,r+n):
                                for cc in range(start,start+k):put(cells,Cell(rr,cc,d,s))
                    r+=n
                self.sheets[name]=Sheet(name,cells)
        elif p.suffix.lower()=='.xlsx':
            w=load_workbook(p,read_only=True,data_only=True)
            try:
                for sh in w:
                    if (sh.max_row or 0)>max_rows or (sh.max_column or 0)>max_cols:raise ValueError('Worksheet dimensions exceed scan bounds')
                    cells={}
                    for r,row in enumerate(sh.iter_rows(max_row=max_rows if sh.max_row is None else sh.max_row,max_col=max_cols if sh.max_column is None else sh.max_column),1):
                        for col,c in enumerate(row,1):
                            v=c.value
                            if v is None:continue
                            if not isinstance(v,(int,float,str,bool)):v=str(v)
                            put(cells,Cell(r,col,v if isinstance(v,str) else None,v,c.number_format))
                    self.sheets[sh.title]=Sheet(sh.title,cells)
            finally:w.close()
        else: raise ValueError('Unsupported workbook')
    def evidence(self,sheet,c):return self.registry.evidence(self.sid,f'sheet={sheet}; cell={c.ref}',c.value())
    def _unique(self,items):
        if not items:raise NotFound('No matching cell')
        if len(items)!=1:raise Ambiguous(f'{len(items)} matching cells: '+', '.join(c.ref for c in items[:12]))
        return items[0]
    def vertical(self,sheet,*,axis,period,column):
        sh=self.sheets[sheet];hits=[]
        for a in sh.labels(axis):
            for h in sh.row(a.row):
                if h.col==a.col or norm(h.label)!=norm(column):continue
                for p in sh.labels(period):
                    if p.col!=a.col or p.row<=a.row:continue
                    # Do not cross another identical axis header.
                    if any(b.col==a.col and a.row<b.row<p.row for b in sh.labels(axis)):continue
                    if (p.row,h.col) in sh.cells:hits.append(sh.get(p.row,h.col))
        return self.evidence(sheet,self._unique(hits))
    def horizontal(self,sheet,*,section,period,metric,block_has=None,unit_anchor=None):
        sh=self.sheets[sheet];hits=[]
        def year(v):return bool(re.fullmatch(r'(?:19|20)\d{2}',norm(v)))
        # A section is a text label followed by a contiguous run of >=2 year cells.
        headers=[]
        for r,rr in sh.byrow.items():
            for c in rr:
                if not isinstance(c.label,str) or year(c.label):continue
                years=[]; col=next((x.col for x in rr if x.col>c.col),c.col+1)
                while (r,col) in sh.cells and year(sh.get(r,col).label):
                    years.append(sh.get(r,col));col+=1
                if len(years)>=2:headers.append((c,years))
        for a,years in headers:
            if norm(a.label)!=norm(section):continue
            if unit_anchor is not None:
                prev=max((b.col for b,_ in headers if b.row==a.row and b.col<a.col),default=0)
                if not any(prev<c.col<=a.col and c.row<a.row for c in sh.labels(unit_anchor)):continue
            end=min((b.row for b,_ in headers if b.col==a.col and b.row>a.row),default=max(sh.byrow)+1)
            block=[c for c in sh.cells.values() if c.col==a.col and a.row<c.row<end]
            if block_has is not None and not any(norm(c.label)==norm(block_has) for c in block):continue
            for h in years:
                if norm(h.label)!=norm(period):continue
                for m in block:
                    if norm(m.label)==norm(metric) and (m.row,h.col) in sh.cells:hits.append(sh.get(m.row,h.col))
        return self.evidence(sheet,self._unique(hits))
    def search(self,terms,sheet=None,limit=20):
        if not terms or not 1<=limit<=100:raise ValueError('Invalid search')
        out=[]
        for name,sh in self.sheets.items():
            if sheet is not None and name!=sheet:continue
            for c in sh.cells.values():
                if all(norm(t) in norm(c.label) for t in terms):out.append(self.evidence(name,c))
                if len(out)>=limit:return out
        return out

def number(ev,mode):
    if mode not in ('display','stored'):raise ValueError('Explicit numeric mode required')
    v=ev.value[mode]
    if isinstance(v,bool) or v is None:raise ValueError('Numeric representation unavailable')
    s=str(v).strip()
    # Only unambiguous English grouping is accepted; never interpret missing markers as zero.
    if not re.fullmatch(r'[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?(?:[eE][+-]?\d+)?',s):raise ValueError(f'Not a supported numeric value: {s}')
    n=Decimal(s.replace(',',''))
    if not n.is_finite():raise ValueError('Nonfinite value')
    return n

def search_text(registry,sid,terms,limit=20):
    if not terms or not 1<=limit<=100:raise ValueError('Invalid search')
    _,p=registry.resolve(sid)
    if p.suffix.lower() in ('.txt','.md'):parts=p.read_text(encoding='utf-8-sig').splitlines();kind='line'
    elif p.suffix.lower() in ('.html','.htm'):
        from native_sources import TextHTML
        parser=TextHTML();parser.feed(p.read_text(encoding='utf-8-sig'));parts=parser.parts;kind='HTML text segment (extracted)'
    else:raise ValueError('Unsupported document type')
    return [registry.evidence(sid,f'{kind} {i}',v) for i,v in enumerate(parts,1) if all(norm(t) in norm(v) for t in terms)][:limit]
