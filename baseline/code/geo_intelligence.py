"""Native spatial operations scoped to the Train Registry. Never repairs geometries."""
import csv, json, struct, sqlite3, re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from contextlib import closing
from shapely.geometry import shape
from shapely import wkb
from shapely.ops import transform
from pyproj import CRS, Transformer
from native_sources import Evidence

class NotFound(ValueError): pass
class Ambiguous(ValueError): pass

def unique(items):
    if not items: raise NotFound('No matching record')
    if len(items)!=1: raise Ambiguous('Multiple matching records')
    return items[0]

def valid(g):
    if g is None or g.is_empty or not g.is_valid: raise ValueError('Missing, empty or invalid geometry; no repair')
    return g

def ident(s):
    if not isinstance(s,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',s): raise ValueError('Invalid SQL identifier')
    return '"'+s+'"'

@dataclass(frozen=True)
class Feature:
    geometry: object
    crs: CRS
    evidence: Evidence


def geojson_crs(obj):
    if 'crs' not in obj: return CRS.from_epsg(4326) # RFC 7946 longitude/latitude
    c=obj['crs']
    if not isinstance(c,dict) or c.get('type')!='name': raise ValueError('Unsupported explicit GeoJSON CRS')
    return CRS.from_user_input(c['properties']['name'])

def decode_gpkg(blob):
    if not isinstance(blob,bytes) or len(blob)<9 or blob[:2]!=b'GP' or blob[2]!=0: raise ValueError('Invalid GeoPackage geometry header')
    flags=blob[3]; env=(flags>>1)&7
    if flags&0xe0 or flags&0x10 or env>4: raise ValueError('Unsupported/empty GeoPackage geometry')
    endian='<' if flags&1 else '>'
    srs=struct.unpack(endian+'i',blob[4:8])[0]; offset=8+{0:0,1:32,2:48,3:48,4:64}[env]
    if len(blob)<=offset: raise ValueError('Truncated GeoPackage geometry')
    return srs,valid(wkb.loads(blob[offset:]))

class Spatial:
    def __init__(self,registry): self.registry=registry
    def _geojson(self,sid):
        _,p=self.registry.resolve(sid)
        if p.suffix.lower()!='.geojson': raise ValueError('Expected GeoJSON')
        o=json.loads(p.read_text(encoding='utf-8-sig'))
        if o.get('type')!='FeatureCollection': raise ValueError('Expected FeatureCollection')
        return o,geojson_crs(o)
    def geojson_feature(self,sid,field,value):
        o,crs=self._geojson(sid)
        matches=[(i,f) for i,f in enumerate(o['features']) if field in (f.get('properties') or {}) and f['properties'][field]==value]
        i,f=unique(matches)
        g=valid(shape(f['geometry'])) if f.get('geometry') else valid(None)
        return Feature(g,crs,self.registry.evidence(sid,f'features[{i}]; properties.{field}={value}',f))
    def gpkg_layers(self,sid):
        _,p=self.registry.resolve(sid)
        if p.suffix.lower()!='.gpkg': raise ValueError('Expected GeoPackage')
        with closing(self.registry._db(p)) as db:
            db.execute('PRAGMA query_only=ON')
            return [dict(zip(('table','geometry_column','geometry_type','srs_id'),r)) for r in db.execute('SELECT table_name,column_name,geometry_type_name,srs_id FROM gpkg_geometry_columns')]
    def gpkg_feature(self,sid,table,field,value):
        layer=unique([r for r in self.gpkg_layers(sid) if r['table']==table]); _,p=self.registry.resolve(sid)
        with closing(self.registry._db(p)) as db:
            db.execute('PRAGMA query_only=ON')
            cols=db.execute('PRAGMA table_info('+ident(table)+')').fetchall(); names={r[1] for r in cols}
            pk=unique([r[1] for r in cols if r[5]==1]); gc=layer['geometry_column']
            if field not in names or field==gc: raise ValueError('Unknown or invalid lookup field')
            rec=unique(db.execute('SELECT '+','.join(map(ident,[pk,gc,field]))+' FROM '+ident(table)+' WHERE '+ident(field)+' IS ? LIMIT 2',(value,)).fetchall())
            srs,g=decode_gpkg(rec[1]);
            if srs!=layer['srs_id']: raise ValueError('Geometry CRS mismatch')
            definition=unique(db.execute('SELECT organization,organization_coordsys_id,definition FROM gpkg_spatial_ref_sys WHERE srs_id=?',(srs,)).fetchall())
            crs=CRS.from_wkt(definition[2]) if definition[2] not in ('undefined','') else None
            if crs is None: raise ValueError('Undefined GeoPackage CRS')
            if definition[0].upper()=='EPSG' and not crs.equals(CRS.from_epsg(definition[1]),ignore_axis_order=True): raise ValueError('Conflicting CRS definition')
            evidence=self.registry.evidence(sid,f'table={table}; {pk}={rec[0]}; {field}={value}',{'key':rec[0],'field':field,'value':rec[2],'geometry_wkb_hex':g.wkb_hex,'native_srs_id':srs,'native_crs':crs.to_string()})
            return Feature(g,crs,evidence)
    def csv_column(self,sid,field):
        _,p=self.registry.resolve(sid)
        if p.suffix.lower()!='.csv': raise ValueError('Expected CSV')
        with p.open(encoding='utf-8-sig',newline='') as f:
            rd=csv.DictReader(f)
            if field not in (rd.fieldnames or []): raise KeyError(field)
            vals=[r[field] for r in rd]
        return vals,self.registry.evidence(sid,f'CSV column={field}; all records',{'records':len(vals),'field':field})
    def gpkg_column(self,sid,table,field):
        _,p=self.registry.resolve(sid)
        if p.suffix.lower()!='.gpkg': raise ValueError('Expected GeoPackage')
        with closing(self.registry._db(p)) as db:
            db.execute('PRAGMA query_only=ON')
            cols={r[1] for r in db.execute('PRAGMA table_info('+ident(table)+')')}
            if field not in cols: raise KeyError(field)
            vals=[r[0] for r in db.execute('SELECT '+ident(field)+' FROM '+ident(table))]
        return vals,self.registry.evidence(sid,f'table={table}; column={field}; all records',{'records':len(vals),'field':field})
    def reconcile(self,csv_sid,gpkg_sid,table,field):
        a,ea=self.csv_column(csv_sid,field); b,eb=self.gpkg_column(gpkg_sid,table,field)
        return {'result':reconcile_keys(a,b),'evidence':[ea.to_dict(),eb.to_dict()]}
    def date_interval(self,sid,field,key,start,end):
        rows=self.registry.csv_find(sid,field,key,limit=2); e=unique(rows)
        a=date.fromisoformat(e.value[start]); b=date.fromisoformat(e.value[end]);
        if b<a: raise ValueError('Reversed date interval')
        return {'start':a.isoformat(),'end':b.isoformat(),'elapsed_days':(b-a).days,'evidence':[e.to_dict()]}

def reconcile_keys(a,b):
    def stats(vals):
        if any(x is not None and not isinstance(x,(str,int)) for x in vals): raise ValueError('Unsupported identifier type')
        # Exact matching; null and blank are tracked separately, no normalisation/coercion.
        c=Counter(x for x in vals if x is not None and x!='')
        return c,{'records':len(vals),'nulls':sum(x is None for x in vals),'blanks':sum(x=='' for x in vals),'duplicate_keys':[{'key':k,'count':n} for k,n in sorted(c.items(),key=lambda x:repr(x[0])) if n>1],'duplicate_excess':sum(n-1 for n in c.values())}
    ca,sa=stats(a);cb,sb=stats(b)
    return {'left':sa,'right':sb,'left_only':sorted(ca.keys()-cb.keys(),key=repr),'right_only':sorted(cb.keys()-ca.keys(),key=repr),'common_unique':len(ca.keys()&cb.keys())}

def project(feature, target):
    dest=CRS.from_user_input(target);g=valid(feature.geometry)
    if not dest.is_projected or len(dest.axis_info)<2 or any(abs(a.unit_conversion_factor-1)>1e-10 for a in dest.axis_info[:2]): raise ValueError('Metric projected CRS required')
    if feature.crs.equals(dest,ignore_axis_order=True): return g,dest
    tr=Transformer.from_crs(feature.crs,dest,always_xy=True)
    return valid(transform(lambda x,y,z=None: tr.transform(x,y,errcheck=True),g)),dest

def area(feature,target):
    if feature.geometry.geom_type not in ('Polygon','MultiPolygon'): raise ValueError('Area requires polygon geometry')
    g,crs=project(feature,target)
    return {'area_m2':g.area,'area_ha':g.area/10000,'target_crs':crs.to_string(),'source_crs':feature.crs.to_string(),'evidence':[feature.evidence.to_dict()]}

def distance(a,b,target):
    ga,crs=project(a,target);gb,_=project(b,target)
    return {'distance_m':ga.distance(gb),'target_crs':crs.to_string(),'evidence':[a.evidence.to_dict(),b.evidence.to_dict()]}

def predicate(a,b,target,operation):
    if operation not in ('intersects','contains','within','covers','touches'): raise ValueError('Unsupported spatial predicate')
    ga,crs=project(a,target);gb,_=project(b,target)
    return {'match':bool(getattr(ga,operation)(gb)),'operation':operation,'target_crs':crs.to_string(),'evidence':[a.evidence.to_dict(),b.evidence.to_dict()]}

def spatial_join(left,right,target,operation='intersects',max_pairs=10000):
    if operation not in ('intersects','contains','within','covers','touches'): raise ValueError('Unsupported spatial predicate')
    if len(left)*len(right)>max_pairs: raise ValueError('Join exceeds pair budget')
    la=[project(f,target)[0] for f in left]; rb=[project(f,target)[0] for f in right]
    return [{'left_index':i,'right_index':j,'evidence':[left[i].evidence.to_dict(),right[j].evidence.to_dict()]} for i,g in enumerate(la) for j,h in enumerate(rb) if getattr(g,operation)(h)]
