"""Incremental deterministic profile expansion. Train and synthetic development only.
Original baseline unchanged. No model, no official Test inference.
"""
import re,time
from decimal import Decimal
from compiled_solver import Compiler as Base, Unsupported, one, matches
from geo_intelligence import project
from table_intelligence import norm

YEAR=r'(?:19|20)\d{2}'

def directed_years(text):
    # Respect explicit argument order rather than sorting periods.
    p=re.findall(r'\bfrom\s+(?:march\s+)?('+YEAR+r')\s+to\s+(?:march\s+)?('+YEAR+r')\b',text)
    if len(p)==1 and p[0][0]!=p[0][1]:return tuple(map(int,p[0]))
    p=re.findall(r'\bbetween\s+('+YEAR+r')\s+and\s+('+YEAR+r')\b',text)
    if len(p)==1 and p[0][0]!=p[0][1]:return tuple(map(int,p[0]))
    return None

class Compiler(Base):
    def transport(self):
        t=self.text
        if self.s.mode!='display':raise Unsupported('Explicit displayed-value convention required')
        if re.search(r'\b(forecast|predict|projected|hypothetical)\b',t):raise Unsupported('Forecast is not a historical lookup')
        cols=['London','England outside London']
        has_outside=bool(re.search(r'\b(?:rest of england|england outside london)\b',t))
        # Avoid the occurrence of London inside the name of another region.
        cleaned=re.sub(r'\b(?:england outside london|rest of england)\b',' ',t)
        detected=([cols[0]] if matches(cleaned,'London') else [])+([cols[1]] if has_outside else [])+(['England'] if matches(cleaned,'England') else [])
        # Same question may explicitly ask both recovery and a comparison.
        if ('bus journey' in t or 'bus journeys' in t) and ('percentage' in t or 'percent' in t) and ('recover' in t or 'original level' in t) and re.search(r'\b(closer|closest|nearer|nearest)\b',t) and len(self.years)==2 and set(detected)==set(cols) and 'march' in t and 'change' not in t:
            m=re.search(r'\b('+YEAR+r')\s+compared\s+with\s+(?:march\s+)?('+YEAR+r')\b',t)
            if m:
                new,old=map(int,m.groups())
                if new<=old:raise Unsupported('Recovery period must be after baseline')
                self.family='baseline_recovery';loc=one(self.vertical_candidates('Passenger journeys (millions)',cols,[old,new]),'journeys table');ids=[]
                for i,col in enumerate(cols):
                    k=f'r{i}';self.v(loc,k+'old',col+' baseline',old,col);self.v(loc,k+'new',col+' recent',new,col);self.calc(k,col+' (% of baseline)',f'{k}new/{k}old*100');ids.append(k)
                self.rank('closer','Closest to 100% of baseline',ids,'closest',target=100);return self.finish(ids+['closer'])
        # Expanded operations require explicit measure, geography and period.
        if ('bus journey' in t or 'bus passenger journey' in t) and 'march' in t:
            if len(detected)==1 and len(self.years)==2 and re.search(r'\b(?:percentage|percent) change\b',t):
                pair=directed_years(t)
                if not pair:raise Unsupported('Explicit temporal direction required')
                old,new=pair;col=detected[0];loc=one(self.vertical_candidates('Passenger journeys (millions)',[col],[old,new]),'journeys table');self.family='temporal_percent_change';self.v(loc,'old',col+' baseline',old,col);self.v(loc,'new',col+' recent',new,col);self.calc('change',col+' percentage change (%)','(new-old)/old*100');return self.finish(['change'])
            if len(self.years)==1:
                y=self.years[0]
                if len(detected)==1 and re.search(r'\bhow many million\b|\btotal (?:number of )?bus (?:passenger )?journeys in millions\b',t) and not re.search(r'\b(?:change|average|ratio|share)\b',t):
                    self.family='direct_journeys';col=detected[0];loc=one(self.vertical_candidates('Passenger journeys (millions)',[col],[y]),'journeys table');self.v(loc,'total',col+' passenger journeys (millions)',y,col);return self.finish(['total'])
                if set(detected)=={'London','England'} and re.search(r'\bratio of london to (?:all )?england\b',t) and re.search(r'\bpercent(?:age)?\b',t):
                    self.family='journeys_share';loc=one(self.vertical_candidates('Passenger journeys (millions)',detected,[y]),'journeys table');self.v(loc,'numerator','London journeys',y,'London');self.v(loc,'denominator','England journeys',y,'England');self.calc('share','London share of England (%)','numerator/denominator*100');return self.finish(['share'])
                if set(detected)==set(cols) and re.search(r'\b(?:greatest|highest|largest)\b',t) and 'total' in t and not re.search(r'\b(?:growth|change|increase|decrease|ratio|share)\b',t):
                    self.family='journeys_max';loc=one(self.vertical_candidates('Passenger journeys (millions)',cols,[y]),'journeys table');self.v(loc,'london','London journeys (millions)',y,cols[0]);self.v(loc,'outside','England outside London journeys (millions)',y,cols[1]);self.rank('winner','Highest journey total',['london','outside']);return self.finish(['london','outside','winner'])
        return super().transport()

    def energy(self):
        t=self.text
        if self.s.mode!='stored':raise Unsupported('Stored-value convention required')
        if re.search(r'\b(forecast|predict|hypothetical|per capita|per inhabitant|per person)\b',t):raise Unsupported('Outside supported energy measurement convention')
        # Fix direction for growth profile; no ambiguous chronological sort.
        if len(self.years)==2 and 'gwh' in t and re.search(r'\b(?:increase|rise|growth)\b',t) and 'percent' in t:
            pair=directed_years(t)
            if not pair:raise Unsupported('Direction of energy change not explicit')
            self.years=list(pair)
            return super().energy()
        # Direct, cross-sectional and mean operations on the publisher schema.
        src=one(self.files('.xlsx'),'energy workbook');w=self.s.book(src['source']); anchor='Energiankulutus (GWh)';sheet=one((n for n,sh in w.sheets.items() if sh.labels(anchor)),'GWh sheet');sh=w.sheets[sheet]
        cities=[name for name in ('Helsinki','Espoo','Vantaa','Kauniainen') if matches(t,name) and sh.labels(name)];metro=bool(re.search(r'\bmetropolitan[- ]area\b',t)); entities=['PKS'] if metro and not cities else cities if not metro else []
        if not entities:raise Unsupported('Unknown or mixed geography')
        def h(k,city,y,metric='Yhteensä'):
            block='Kaukolämpö' if metric=='Yhteensä' else 'Asuminen'
            self.call('horizontal',id=k,label=f'{city} {metric} {y} (GWh)',source=src['source'],sheet=sheet,section=city,period=y,metric=metric,block_has=block,unit_anchor=anchor,mode='stored')
        if len(entities)==2 and len(self.years)==1 and re.search(r'\b(?:residential|homes|households)\b',t) and re.search(r'\b(?:share|proportion|fraction)\b',t) and 'percentage points' in t:
            self.family='sector_share';y=self.years[0];ids=[]
            for i,city in enumerate(entities):
                k=f'c{i}';h(k+'home',city,y,'Asuminen');h(k+'total',city,y);self.calc(k,city+' residential share (%)',f'{k}home/{k}total*100');ids.append(k)
            self.rank('higher','Higher residential share',ids);self.calc('gap','Difference (percentage points)',f'abs({ids[0]}-{ids[1]})');return self.finish(ids+['higher','gap'])
        if 'gwh' in t and len(self.years)==1 and len(entities)==1 and re.search(r'\btotal energy consumption\b',t) and not re.search(r'\b(?:residential|share|change|average|difference|growth|increase|decrease)\b',t):
            self.family='energy_total';h('total',entities[0],self.years[0]);return self.finish(['total'])
        if 'gwh' in t and len(self.years)==1 and len(entities)==2 and 'absolute difference' in t and 'total' in t and 'residential' not in t:
            self.family='energy_cross_difference';h('a',entities[0],self.years[0]);h('b',entities[1],self.years[0]);self.calc('difference',f'Absolute difference {entities[0]} / {entities[1]} (GWh)','abs(a-b)');return self.finish(['difference'])
        if 'gwh' in t and len(entities)==1 and 2<=len(self.years)<=10 and re.search(r'\b(?:average|mean) annual consumption\b',t) and not re.search(r'\b(?:residential|growth|change|increase|decrease)\b',t):
            self.family='energy_mean'; ids=[]
            # Only explicit list or complete consecutive interval, never impute gaps.
            if self.years!=list(range(self.years[0],self.years[-1]+1)):raise Unsupported('Annual mean requires consecutive stated years')
            for i,y in enumerate(self.years):
                k=f'y{i}';h(k,entities[0],y);ids.append(k)
            self.calc('mean','Mean annual consumption (GWh)','('+'+'.join(ids)+f')/{len(ids)}');return self.finish(['mean'])
        return super().energy()

    def greenery(self):
        t=self.text
        if re.search(r'\b(forecast|predict|hypothetical)\b',t):raise Unsupported('Not a historical source operation')
        if 'british national grid' in t and '.geojson' in t:
            src=self.named('.geojson'); sid=self.s.sid(src['source']);p=self.s.preview(src['source']);field=one((x for x in p['properties'] if norm(x)=='reference'),'reference field');obj,_=self.s.spatial._geojson(sid);keys={str(f.get('properties',{}).get(field)) for f in obj['features']};found=sorted(x for x in keys if x not in ('None','') and matches(self.q,x))
            if ('area' in t or 'occupied' in t) and ('square metres' in t or 'square meters' in t) and 'hectares' not in t and len(found)==1:
                self.family='area_m2';self.call('area',id='area_m2',label='Published area (m²)',source=src['source'],field=field,value=found[0],target_crs=27700,unit='m2');return self.finish(['area_m2'])
            if re.search(r'\b(?:combined|sum of|total) area\b',t) and 'hectares' in t and 2<=len(found)<=10:
                # Sum areas only for disjoint interiors (boundary touching is permitted).
                self.family='combined_area';features=[self.s.spatial.geojson_feature(sid,field,k) for k in found];geoms=[project(f,27700)[0] for f in features]
                if any(a.intersection(b).area>0 for i,a in enumerate(geoms) for b in geoms[i+1:]):raise Unsupported('Overlapping features: union vs sum must be clarified')
                ids=[]
                for i,key in enumerate(found):
                    k=f'a{i}';self.call('area',id=k,label=key+' area (ha)',source=src['source'],field=field,value=key,target_crs=27700,unit='ha');ids.append(k)
                self.calc('combined_area','Combined area (ha)','+'.join(ids));return self.finish(['combined_area'])
            if 'straight-line distance' in t and ('metres' in t or 'meters' in t) and len(found)==2:
                from geo_intelligence import distance
                self.family='point_distance';a,b=[self.s.spatial.geojson_feature(sid,field,k) for k in found]
                if any(f.geometry.geom_type!='Point' for f in [a,b]):raise Unsupported('Straight-line distance profile requires two points')
                result=distance(a,b,27700);self.s.entry('distance','Straight-line distance (m)',Decimal(str(result['distance_m'])),result['evidence'],derivation={'method':'planar distance','crs':'EPSG:27700'});return self.finish(['distance'])
            if 'perimeter' in t and ('metres' in t or 'meters' in t) and len(found)==1:
                self.family='perimeter';f=self.s.spatial.geojson_feature(sid,field,found[0]);g,_=project(f,27700)
                if g.geom_type not in ('Polygon','MultiPolygon'):raise Unsupported('Perimeter requires polygon')
                if g.geom_type!='Polygon' or len(g.interiors):raise Unsupported('Complex polygon perimeter convention not explicit')
                self.s.entry('perimeter','Polygon perimeter (m)',Decimal(str(g.length)),[f.evidence.to_dict()],derivation={'method':'polygon boundary length','crs':'EPSG:27700'});return self.finish(['perimeter'])
        if 'made' in t and 'confirmed' in t and 'days' in t and re.search(r'\bincluding (?:both dates|both days|the starting and ending days)\b',t) and 'excluding' not in t:
            self.family='inclusive_dates';src=self.named('.csv');cols=src['columns'];field=one((x for x in cols if norm(x)=='reference'),'reference field');start=one((x for x in cols if norm(x).replace('-','_')=='made_date'),'start');end=one((x for x in cols if norm(x).replace('-','_')=='confirmed_date'),'end');vals,_=self.s.spatial.csv_column(self.s.sid(src['source']),field);key=one((x for x in set(vals) if x and matches(self.q,x)),'explicit reference')
            self.call('dates',id='dates',label='Made and confirmed dates',source=src['source'],field=field,key=key,start=start,end=end);entry=self.s.ledger['dates'];v=Decimal(entry['value']['elapsed_days'])+1;self.s.entry('days','Inclusive calendar days',v,entry['evidence'],derivation={'input':'dates','operation':'elapsed_days+1'});return self.finish(['days'])
        return super().greenery()

def solve(data,q):
    started=time.perf_counter();c=None;answer=None;error=None
    try:
        c=Compiler(data,q);fn={'transport':c.transport,'urban_greenery':c.greenery,'buildings_energy':c.energy}.get(q['Domain'])
        if fn is None:raise Unsupported('Unsupported domain')
        answer=fn()
    except Exception as exc:error=f'{type(exc).__name__}: {exc}'
    return {'id':q['ID'],'domain':q['Domain'],'question':q['Question'],'status':'GENERATED_REQUIRES_REVIEW' if answer else 'UNRESOLVED','family':c.family if c else None,'answer':answer,'error':error,'ledger':c.s.ledger if c else {},'trace':c.s.trace if c else [],'final':c.s.final if c else None,'seconds':round(time.perf_counter()-started,4),'model_calls':0,'generated_tokens':0,'test_predictions':0}
