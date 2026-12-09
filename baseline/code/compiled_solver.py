"""Deterministic-first development solver. Train only; restricted schema profiles.
No reference answers or fixed cell coordinates. No generative calls.
Unsupported/ambiguous requests fail closed. Not a submission pipeline.
"""
import re, time, json
from pathlib import Path
from decimal import Decimal
from table_intelligence import norm, NotFound, Ambiguous
from question_planner import Session
from native_sources import Registry

class Unsupported(ValueError): pass

def one(items, label):
    items=list(items)
    if len(items)!=1: raise Unsupported(f'{label}: expected one candidate, got {len(items)}')
    return items[0]

def years(q): return sorted(set(map(int,re.findall(r'\b(?:19|20)\d{2}\b',q))))

def matches(txt, term): return bool(re.search(r'(?<!\w)'+re.escape(term.casefold())+r'(?!\w)',txt.casefold()))

class Compiler:
    def __init__(self,data,q):
        self.q=q['Question']; self.text=self.q.casefold();self.years=years(self.q)
        self.s=Session(Registry(data,q['ID']),q['Context']); self.catalog=self.s.catalog();self.family=None
    def call(self,tool,**args):
        r=self.s.batch([{'tool':tool,'args':args}])[0]
        if not r['ok']: raise Unsupported(r['error'])
        return r['result']
    def get(self,k):return self.s.ledger[k]['value']
    def calc(self,k,label,expr):self.call('calc',id=k,label=label,expr=expr)
    def rank(self,k,label,ids,operation='max',**kw):self.call('rank',id=k,label=label,ids=ids,operation=operation,**kw)
    def files(self,ext):return [x for x in self.catalog if x['format']==ext]
    def named(self,ext):return one((x for x in self.files(ext) if x['file'].lower() in self.text),'named '+ext)
    def finish(self,keys):
        self.call('finish',ids=keys);return self.s.render()
    def vertical_candidates(self,metric,cols,periods):
        # Metric must match unit header exactly, not just a substring in title.
        found=[]
        for src in self.files('.ods'):
            try:w=self.s.book(src['source'])
            except (ValueError,LookupError):continue
            for name,sh in w.sheets.items():
                if not sh.labels(metric):continue
                if not sh.labels('Year ending March'):continue
                try:
                    for col in cols:
                        for p in periods:w.vertical(name,axis='Year ending March',period=p,column=col)
                except (NotFound,Ambiguous):continue
                found.append((src['source'],name))
        return found
    def v(self,loc,k,label,year,col):
        src,sheet=loc;self.call('vertical',id=k,label=label,source=src,sheet=sheet,axis='Year ending March',period=year,column=col,mode='display')
    def search(self,k,label,src,terms,sheet=None):
        a={'id':k,'label':label,'source':src,'terms':terms,'limit':10}
        if sheet:a['sheet']=sheet
        self.call('search',**a)
    def transport(self):
        t=self.text
        if self.s.mode!='display':raise Unsupported('Expected explicit displayed-value convention')
        if 'per bus passenger journey' in t and 'distance' in t and 'national travel survey' in t:
            self.family='distance_per_journey'; y=one(self.years,'period')
            # This profile is restricted to national estimates and methodology explicitly covered by note.
            if not matches(t,'England') or matches(t,'London'):raise Unsupported('Other geography not yet supported')
            km=one(self.vertical_candidates('Passenger kilometres (billions)',['England'],[y]),'passenger-km table')
            journeys=one(self.vertical_candidates('Passenger journeys (millions)',['England'],[y]),'journeys table')
            self.v(km,'km','Passenger kilometres (billions)',y,'England');self.v(journeys,'journeys','Passenger journeys (millions)',y,'England')
            self.calc('mean','Average kilometres per passenger journey','km*1000/journeys')
            self.search('method','Published methodology',km[0],['National Travel Survey',f'calendar year {y-1}',f'March {y}'],sheet='Notes')
            return self.finish(['mean','method'])
        if 'operating revenue' in t and '[z]' in t and 'zero' in t:
            self.family='missing_marker';y=one(self.years,'period'); cols=['English metropolitan areas','English non-metropolitan areas']; found=[]
            # Distinguish price series: only select candidate with both markers AND note for requested year.
            for src in self.files('.ods'):
                try:w=self.s.book(src['source'])
                except (ValueError,LookupError):continue
                for name,sh in w.sheets.items():
                    if not sh.labels('£ (millions)') or not any('operating revenue' in str(c.label).casefold() for c in sh.row(1)):continue
                    if 'constant prices' in t and not any('constant prices' in str(c.label).casefold() for c in sh.row(1)):continue
                    if 'current prices' in t and not any('current prices' in str(c.label).casefold() for c in sh.row(1)):continue
                    try:
                        markers=[w.vertical(name,axis='Year ending March',period=y,column=c).value['display'] for c in cols]
                    except (NotFound,Ambiguous):continue
                    if markers==['[z]','[z]'] and w.search(['[z] = not applicable'],sheet=name) and w.search(['cannot be split',str(y)],sheet='Notes'):found.append((src['source'],name))
            loc=one(found,'marker with matching published note')
            self.v(loc,'metro',cols[0],y,cols[0]);self.v(loc,'nonmetro',cols[1],y,cols[1]);self.search('legend','Marker meaning',loc[0],['[z] = not applicable'],sheet=loc[1]);self.search('note','Published limitation',loc[0],['cannot be split',str(y)],sheet='Notes')
            return 'No. [z] is not a measured zero; the selected source does not support assigning a zero share on this basis. The evidence below identifies the price series and its published limitation.\n'+self.finish(['metro','nonmetro','legend','note'])
        if ('bus journey' in t or 'ridership' in t) and ('percentage' in t or 'percent' in t) and ('closer' in t or 'closest' in t):
            self.family='baseline_recovery';
            if len(self.years)!=2:raise Unsupported('Expected two years')
            old,new=self.years
            if 'rest of england' not in t and 'england outside london' not in t:raise Unsupported('Unknown comparison geography')
            if not matches(t,'London') or 'march' not in t:raise Unsupported('Missing geography or March period')
            # Avoid ambiguous direction: this profile expects a later-to-earlier recovery comparison.
            if 'percentage change' in t or 'percentage points' in t:raise Unsupported('Different operation')
            if not re.search(rf'\b{new}\b[^.?]{{0,40}}\b(?:with|to|of|against)\b[^.?]{{0,30}}\b{old}\b',t):raise Unsupported('Comparison direction unconfirmed')
            cols=['London','England outside London'];loc=one(self.vertical_candidates('Passenger journeys (millions)',cols,[old,new]),'journeys table');ids=[]
            for i,col in enumerate(cols):
                k=f'r{i}';self.v(loc,k+'old',col+' baseline',old,col);self.v(loc,k+'new',col+' recent',new,col);self.calc(k,col+' (% of baseline)',f'{k}new/{k}old*100');ids.append(k)
            self.rank('closer','Closest to 100% of baseline',ids,'closest',target=100);return self.finish(ids+['closer'])
        raise Unsupported('Unsupported transport intent')
    def energy(self):
        t=self.text
        if self.s.mode!='stored':raise Unsupported('Expected stored-value convention')
        src=one(self.files('.xlsx'),'energy workbook');w=self.s.book(src['source'])
        # Publisher schema vocabulary (not answer or question IDs).
        anchor='Energiankulutus (GWh)';sheet=one((n for n,sh in w.sheets.items() if sh.labels(anchor)),'GWh sheet');sh=w.sheets[sheet]
        cities=[name for name in ('Helsinki','Espoo','Vantaa','Kauniainen') if matches(t,name) and sh.labels(name)]
        metro='metropolitan-area' in t or 'metropolitan area' in t
        if metro and cities:raise Unsupported('Mixed aggregate and city scope')
        entities=['PKS'] if metro else cities
        if not entities:raise Unsupported('No recognised energy geography')
        def h(k,city,y,metric):
            block='Kaukolämpö' if metric=='Yhteensä' else 'Asuminen'
            self.call('horizontal',id=k,label=f'{city} {metric} {y} (GWh)',source=src['source'],sheet=sheet,section=city,period=y,metric=metric,block_has=block,unit_anchor=anchor,mode='stored')
        if 'residential' in t and 'share' in t and 'percentage points' in t:
            self.family='sector_share';y=one(self.years,'period')
            if len(entities)!=2:raise Unsupported('Expected two cities')
            ids=[]
            for i,city in enumerate(entities):
                k=f'c{i}';h(k+'home',city,y,'Asuminen');h(k+'total',city,y,'Yhteensä');self.calc(k,city+' residential share (%)',f'{k}home/{k}total*100');ids.append(k)
            self.rank('higher','Higher residential share',ids);self.calc('gap','Difference (percentage points)',f'abs({ids[0]}-{ids[1]})');return self.finish(ids+['higher','gap'])
        if len(self.years)==2 and 'gwh' in t and ('increase' in t or 'rise' in t or 'growth' in t) and ('percent' in t):
            self.family='energy_growth';old,new=self.years;deltas=[];rates=[]
            for i,city in enumerate(entities):
                k=f'c{i}';h(k+'old',city,old,'Yhteensä');h(k+'new',city,new,'Yhteensä');self.calc(k+'delta',city+' change (GWh)',f'{k}new-{k}old');self.calc(k+'growth',city+' change (%)',f'{k}delta/{k}old*100');deltas.append(k+'delta');rates.append(k+'growth')
            if len(entities)>1:
                if not ('largest' in t and 'fastest' in t):raise Unsupported('Ranking not requested')
                self.rank('largest','Largest increase (GWh)',deltas);self.rank('fastest','Fastest percentage growth (%)',rates);return self.finish(['largest','fastest'])
            if 'residential' not in t:return self.finish(deltas+rates)
            h('homeold',entities[0],old,'Asuminen');h('homenew',entities[0],new,'Asuminen');self.calc('homedelta','Residential consumption change (GWh)','homenew-homeold'); self.calc('gap','Total minus residential change (GWh)',f'{deltas[0]}-homedelta')
            equal=self.get(deltas[0])==self.get('homedelta')
            return ('Yes. The changes are equal.' if equal else 'No. The residential and total changes differ.')+'\n'+self.finish(deltas+rates+['homedelta','gap'])
        raise Unsupported('Unsupported energy intent')
    def greenery(self):
        t=self.text
        if 'area' in t and 'hectares' in t and 'british national grid' in t:
            self.family='projected_area';src=self.named('.geojson');p=self.s.preview(src['source']);field=one((x for x in p['properties'] if norm(x)=='reference'),'reference field');obj,_=self.s.spatial._geojson(self.s.sid(src['source']));keys={str(f.get('properties',{}).get(field)) for f in obj['features']};key=one((x for x in keys if x not in ('None','') and matches(self.q,x)),'explicit reference');self.call('area',id='area',label='Published area (ha)',source=src['source'],field=field,value=key,target_crs=27700,unit='ha');return self.finish(['area'])
        if 'geopackage' in t and 'csv' in t and 'reference' in t and ('duplicate' in t or 'only one' in t):
            self.family='identifier_reconciliation'; gp=one(self.files('.gpkg'),'GeoPackage source');layer=one(self.s.preview(gp['source']),'GeoPackage layer');field=one((x for x in layer['columns'] if norm(x)=='reference'),'reference field'); cand=[x for x in self.files('.csv') if x['file'].casefold() in t];
            if not cand and 'point csv' in t:
                # CSV geometry type is checked using native WKT, never inferred from filename alone.
                import csv
                from shapely import wkt
                for x in self.files('.csv'):
                    _,p=self.s.reg.resolve(self.s.sid(x['source']))
                    with p.open(encoding='utf-8-sig',newline='') as f:
                        rd=csv.DictReader(f); geom=[c for c in rd.fieldnames or [] if norm(c) in ('wkt','wkt_geom')]
                        if len(geom)!=1 or field not in (rd.fieldnames or []):continue
                        vals=[r[geom[0]] for r in rd];
                    # Reject non-point WKT before decoding; a malformed non-point candidate
                    # cannot prevent consideration of other sources.
                    if vals and all(v and re.match(r'^\s*POINT\s*\(',v,re.I) for v in vals):
                        try:
                            if all(wkt.loads(v).geom_type=='Point' for v in vals):cand.append(x)
                        except Exception as exc:
                            raise Unsupported(f'Invalid candidate point geometry: {x["file"]}: {exc}')
            src=one(cand,'matching explicit or point CSV');self.call('reconcile',id='refs',label='Reference reconciliation',csv_source=src['source'],gpkg_source=gp['source'],table=layer['table'],field=field);return self.finish(['refs'])
        if 'made' in t and 'confirmed' in t and 'days' in t:
            self.family='elapsed_days';src=self.named('.csv');col=src['columns'];field=one((x for x in col if norm(x)=='reference'),'reference field');start=one((x for x in col if norm(x).replace('-','_')=='made_date'),'start date');end=one((x for x in col if norm(x).replace('-','_')=='confirmed_date'),'end date');vals,_=self.s.spatial.csv_column(self.s.sid(src['source']),field);key=one((x for x in set(vals) if x and matches(self.q,x)),'explicit identifier');
            if 'excluding' not in t:raise Unsupported('Elapsed-day convention not explicit')
            self.call('dates',id='dates',label='Made date; confirmed date; elapsed days (exclusive start)',source=src['source'],field=field,key=key,start=start,end=end);return self.finish(['dates'])
        raise Unsupported('Unsupported greenery intent')

def solve(data,q):
    started=time.perf_counter();c=None; answer=None;error=None
    try:
        c=Compiler(data,q); fn={'transport':c.transport,'urban_greenery':c.greenery,'buildings_energy':c.energy}.get(q['Domain']);
        if fn is None:raise Unsupported('Unsupported domain')
        answer=fn()
    except Exception as exc:error=f'{type(exc).__name__}: {exc}'
    return {'id':q['ID'],'domain':q['Domain'],'question':q['Question'],'status':'GENERATED_REQUIRES_REVIEW' if answer else 'UNRESOLVED','family':c.family if c else None,'answer':answer,'error':error,'ledger':c.s.ledger if c else {},'trace':c.s.trace if c else [],'final':c.s.final if c else None,'seconds':round(time.perf_counter()-started,4),'model_calls':0,'generated_tokens':0,'test_predictions':0}
