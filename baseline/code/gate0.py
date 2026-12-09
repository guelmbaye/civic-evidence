"""CIVIC-EVIDENCE Gate 0: provenance audit and Train-only calculation checks.
No Test question content is used for development. No submission is written.
"""
import argparse, csv, hashlib, json, re, shutil, sqlite3, tempfile, zipfile
from collections import Counter
from datetime import date
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from decimal import Decimal

T='{urn:oasis:names:tc:opendocument:xmlns:table:1.0}'
X='{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'
O='{urn:oasis:names:tc:opendocument:xmlns:office:1.0}'
META=('Train.csv','Test.csv','SourceManifest.csv','AllowedDatasets.csv','SampleSubmission.md','StarterNotebook.ipynb')

def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def require(ok,msg):
    if not ok: raise ValueError(msg)
def prepare(archive, data):
    data.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        byname={}
        for i in z.infolist():
            if i.is_dir(): continue
            name=PurePosixPath(i.filename).name
            require(name not in byname,'Duplicate basename: '+name)
            byname[name]=i
        for name in META:
            require(name in byname,'Missing '+name)
            with z.open(byname[name]) as src, (data/name).open('wb') as dst: shutil.copyfileobj(src,dst)
        candidates=[]
        for name,i in byname.items():
            if name in META: continue
            with z.open(i) as f:
                if f.read(4)==b'PK\x03\x04': candidates.append(i)
        require(len(candidates)==1,'Expected exactly one nested source ZIP')
        with z.open(candidates[0]) as src, (data/'SourceMaterials.zip').open('wb') as dst: shutil.copyfileobj(src,dst)
    extract(data)

def extract(data):
    manifest=rows(data/'SourceManifest.csv'); expected={x['File']:int(x['Bytes']) for x in manifest}
    with zipfile.ZipFile(data/'SourceMaterials.zip') as z:
        actual={i.filename:i.file_size for i in z.infolist() if not i.is_dir()}
        require(len(actual)==len(z.infolist()) and actual==expected,'Nested archive differs from manifest')
        for name in actual:
            p=PurePosixPath(name)
            require(p.parts[0]=='sources' and len(p.parts)==2 and '..' not in p.parts and '\\' not in name,'Unsafe source path')
            dst=data.joinpath(*p.parts); dst.parent.mkdir(exist_ok=True)
            require(dst.resolve().is_relative_to(data.resolve()),'Unsafe destination')
            with z.open(name) as src, dst.open('wb') as out: shutil.copyfileobj(src,out)

def audit(data):
    manifest=rows(data/'SourceManifest.csv'); byid={r['Source_ID']:r for r in manifest}
    require(len(byid)==len(manifest),'Duplicate source IDs')
    for r in manifest:
        p=data/r['File']; require(p.is_file() and p.stat().st_size==int(r['Bytes']),'Size/missing: '+r['File'])
        require(sha(p)==r['SHA256'],'SHA mismatch: '+r['File'])
    train,test=rows(data/'Train.csv'),rows(data/'Test.csv')
    sets=[]
    for name,records in [('Train',train),('Test',test)]:
        ids=[r['ID'] for r in records]; require(len(set(ids))==len(ids),'Duplicate question ID')
        for r in records:
            for s in json.loads(r['Source_IDs']): require(s in byid and byid[s]['Source_Set']==name,'Source split mismatch '+s)
        sets.append(set(ids))
    require(not sets[0]&sets[1],'Train/Test ID overlap')
    sample=re.findall(r'^## (.+)$',(data/'SampleSubmission.md').read_text(encoding='utf-8'),re.M)
    require(sample==[r['ID'] for r in test],'Sample IDs/order mismatch')
    return {'source_count':len(manifest),'sha256_verified':len(manifest),'bytes':sum(int(r['Bytes']) for r in manifest),'sets':dict(Counter(r['Source_Set'] for r in manifest)), 'train_domains':dict(Counter(r['Domain'] for r in train)), 'test_domains':dict(Counter(r['Domain'] for r in test)), 'test_cases':len({r['Case_ID'] for r in test}), 'test_questions':len(test),'sample_order_ok':True}

class TrainSources:
    def __init__(self,data):
        self.data=data; self.manifest=rows(data/'SourceManifest.csv')
    def source(self,name):
        items=[r for r in self.manifest if r['Original_File']==name and r['Source_Set']=='Train']
        require(len(items)==1,'Train source not unique: '+name)
        r=items[0]; return self.data/r['File'],r['Source_ID']
    def evidence(self,name,loc,claim): return f'{self.source(name)[1]} | {name}, {loc} | {claim}'

def ods_cell(path,sheet,ref):
    m=re.fullmatch(r'([A-Z]+)([1-9]\d*)',ref); require(m is not None,'Invalid cell address')
    col=0
    for c in m[1]: col=col*26+ord(c)-64
    row=int(m[2]); pos=1
    with zipfile.ZipFile(path) as z: root=ET.fromstring(z.read('content.xml'))
    tab=next(t for t in root.iter(T+'table') if t.get(T+'name')==sheet)
    for r in tab.iter(T+'table-row'):
        n=int(r.get(T+'number-rows-repeated','1'))
        if pos<=row<pos+n:
            j=1
            for c in r:
                if c.tag not in (T+'table-cell',T+'covered-table-cell'): continue
                k=int(c.get(T+'number-columns-repeated','1'))
                if j<=col<j+k:
                    return {'display':' '.join(''.join(x.itertext()) for x in c.iter(X+'p')),'stored':c.get(O+'value')}
                j+=k
            break
        pos+=n
    raise KeyError((sheet,ref))

def displayed_number(path,sheet,ref):
    val=ods_cell(path,sheet,ref)['display'].replace(',','').strip()
    require(re.fullmatch(r'-?\d+(\.\d+)?',val) is not None,'Not a displayed numeric cell: '+val)
    return Decimal(val)

def pct(a,b): return a/b*100

def train_checks(data):
    from shapely.geometry import shape
    from shapely.ops import transform
    from pyproj import Transformer
    from openpyxl import load_workbook
    src=TrainSources(data); results=[]
    def check(name,actual,expected,evidence):
        require(actual==expected,f'{name}: {actual!r} != {expected!r}')
        results.append({'check':name,'actual':actual,'expected':expected,'evidence':evidence,'pass':True})
    def ev(name,loc,claim): return src.evidence(name,loc,claim)
    zones='zones-2026-06-23.geojson'; features=json.loads(src.source(zones)[0].read_text(encoding='utf-8'))['features']
    f=next(f for f in features if f['properties']['reference']=='1912/A1'); geom=shape(f['geometry']); require(geom.is_valid,'Invalid original polygon')
    area=transform(Transformer.from_crs(4326,27700,always_xy=True).transform,geom).area/10000
    check('greenery.area_ha',round(area,2),3.48,[ev(zones,'properties.reference=1912/A1',f'Valid geometry; EPSG:27700 area {area:.8f} ha')])
    csvname='tpo-trees.csv'; gpkg='trees.gpkg'; a=[r['reference'] for r in rows(src.source(csvname)[0])]
    with sqlite3.connect(src.source(gpkg)[0].resolve().as_uri()+'?mode=ro',uri=True) as db: b=[r[0] for r in db.execute('SELECT reference FROM ezytreevcurrenttpotrees')]
    check('greenery.reference_join',[len(set(a)-set(b)),len(set(b)-set(a)),len(a)-len(set(a)),len(b)-len(set(b))],[0,0,0,0],[ev(csvname,'reference column',f'{len(a)} rows'),ev(gpkg,'ezytreevcurrenttpotrees.reference',f'{len(b)} rows')])
    reg='trees-dataset-2026-06-23.csv'; r=next(r for r in rows(src.source(reg)[0]) if r['reference']=='TPO453')
    check('greenery.order_dates',[r['made_date'],r['confirmed_date'],(date.fromisoformat(r['confirmed_date'])-date.fromisoformat(r['made_date'])).days],['2018-04-20','2018-05-25',35],[ev(reg,'reference=TPO453; made_date; confirmed_date','Dates and day difference')])
    bus='bus01.ods'; path=src.source(bus)[0]; vals={c:displayed_number(path,'BUS01a',c) for c in ['H23','H29','T23','T29','P29']}
    check('transport.recovery_pct',[round(float(pct(vals['H29'],vals['H23'])),2),round(float(pct(vals['T29'],vals['T23'])),2)],[82.85,87.60],[ev(bus,f'BUS01a {c}',str(v)) for c,v in vals.items() if c!='P29'])
    rev='bus04ii.ods'; p=src.source(rev)[0]; codes=[ods_cell(p,'BUS04aii',c)['display'] for c in ['C26','D26']]; legend=ods_cell(p,'BUS04aii','A3')['display']; note=ods_cell(p,'Notes','B7')['display']
    check('transport.not_applicable',[codes,'[z] = not applicable' in legend,'cannot be split' in note],[['[z]','[z]'],True,True],[ev(rev,'BUS04aii A3,C26:D26',legend),ev(rev,'Notes B7',note)])
    dist='bus03.ods'; p=src.source(dist)[0]; km=displayed_number(p,'BUS03a_km','E29'); note=ods_cell(p,'Notes','B4')['display']
    check('transport.distance_km',[round(float(km*1000/vals['P29']),2),'calendar year 2024' in note],[6.07,True],[ev(dist,'BUS03a_km E29',f'{km} billion passenger-km'),ev(bus,'BUS01a P29',f"{vals['P29']} million journeys"),ev(dist,'Notes B4',note)])
    e='Paakaupunkiseudun_energiankulutus_1990_ja_2000-2024.xlsx'; wb=load_workbook(src.source(e)[0],read_only=True,data_only=True); s=wb['Tulokset']; v=lambda c:Decimal(str(s[c].value))
    diff=lambda row:v(f'AA{row}')-v(f'Z{row}')
    num=lambda d:round(float(d),2)
    evidence=lambda cells:[ev(e,'Tulokset '+c,str(v(c))) for c in cells]
    check('energy.metro_growth',[num(diff(9)),num(pct(diff(9),v('Z9'))),num(diff(11))],[1964.06,8.07,31.02],evidence(['AA9','Z9','AA11','Z11']))
    h=pct(v('AA24'),v('AA22')); esp=pct(v('AA37'),v('AA35'))
    check('energy.residential_share',[num(h),num(esp),num(esp-h)],[45.45,51.09,5.64],evidence(['AA24','AA22','AA37','AA35']))
    rr={'Helsinki':22,'Espoo':35,'Vantaa':48}; d={n:diff(r) for n,r in rr.items()}; g={n:pct(d[n],v(f'Z{r}')) for n,r in rr.items()}; a=max(d,key=d.get); b=max(g,key=g.get)
    check('energy.city_growth',[a,num(d[a]),b,num(g[b])],['Helsinki',1424.36,'Helsinki',10.75],evidence([c for r in rr.values() for c in [f'AA{r}',f'Z{r}']]))
    wb.close(); return results

def main():
    p=argparse.ArgumentParser(); p.add_argument('--data',type=Path,required=True); p.add_argument('--archive',type=Path); p.add_argument('--report',type=Path,default=Path('gate0-report.json')); a=p.parse_args()
    if a.archive: prepare(a.archive,a.data)
    elif not (a.data/'sources').is_dir(): extract(a.data)
    report={'audit':audit(a.data),'train_checks':train_checks(a.data),'model_execution':'NOT_RUN','test_predictions':0}
    a.report.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('DATA:',report['audit']['sha256_verified'],'SHA256 PASS')
    for r in report['train_checks']: print('PASS',r['check'],r['actual'])
    print('TRAIN:',len(report['train_checks']),'checks PASS (known-answer development fixtures; not a leaderboard score)')
    print('LLM: NOT_RUN | Test predictions: 0 | Report:',a.report)
if __name__=='__main__':main()
