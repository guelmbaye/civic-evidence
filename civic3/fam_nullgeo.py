"""Famille « GeoJSON sans géométrie » : collections GeoJSON dont les entités n'ont pas de géométrie utilisable,
pour les questions qui demandent de placer ou cartographier les enregistrements.

Reconnue à la STRUCTURE (FeatureCollection dont aucune entité n'a de géométrie non nulle) et à la demande
(placer, cartographier, localiser). Les champs des propriétés sont relus pour dire s'ils portent des coordonnées
ou une adresse ; la mise en garde est lue dans le guide fourni.
"""
from __future__ import annotations

import json
import re

from core import Fact, read_text

NAME = 'nullgeo'
COORD = re.compile(r'^(lat|latitude|lon|lng|long|longitude|x|y|easting|northing|coordinates?|geom|geometry|wkt|address|adresse|postcode|eircode)$', re.I)


def n(x) -> str:
    return f'{x:,}'


def _usable(g) -> bool:
    if not isinstance(g, dict) or not g.get('type'):
        return False
    if g['type'] == 'GeometryCollection':
        return any(_usable(x) for x in g.get('geometries') or [])
    coords = g.get('coordinates')

    def has_num(c):
        if isinstance(c, (int, float)):
            return True
        return isinstance(c, list) and any(has_num(x) for x in c)
    return has_num(coords)


class Ctx:
    def __init__(self, q):
        self.q = q
        self.low = q.text.lower()
        self.layers, self.guide = [], None
        for s in q.sources:
            try:
                if s.ext in ('.geojson', '.json') and s.path.stat().st_size < 20_000_000:
                    d = json.loads(read_text(s.path))
                    if (isinstance(d, dict) and d.get('type') == 'FeatureCollection' and isinstance(d.get('features'), list) and d['features']
                            and all(isinstance(f, dict) and f.get('type') == 'Feature' and 'geometry' in f and isinstance(f.get('properties'), dict) for f in d['features'])):
                        self.layers.append((s, d))
                elif s.ext in ('.md', '.txt'):
                    self.guide = s
            except Exception:
                continue

    @property
    def ok(self):
        asks = re.search(r'\bmap\b|locate|location|geometr|coordinates|plot', self.low)
        empty = any(not any(_usable(f.get('geometry')) for f in d['features']) for _, d in self.layers)
        return bool(self.layers) and bool(asks) and empty


def applies(q) -> bool:
    return Ctx(q).ok


def facts_for(q):
    c = Ctx(q)
    if not c.ok:
        return [], []
    facts = []
    per = []
    for s, d in c.layers:
        feats = d['features']
        usable = sum(1 for f in feats if _usable(f.get('geometry')))
        nulls = sum(1 for f in feats if f.get('geometry') is None)
        keys = sorted({k for f in feats for k in (f.get('properties') or {})})
        per.append((s, len(feats), usable, nulls, keys))
    none = all(u == 0 for _, _, u, _, _ in per)
    lead = ('No: neither file can place the buildings on a map. ' if none and len(per) > 1 else 'No: the file cannot place the records on a map. ' if none else '')
    facts.append(Fact(lead + ' '.join(f'{s.name} contains {n(k)} features and {n(u)} usable geometries ({n(nl)} have "geometry": null).' for s, k, u, nl, _ in per),
                      per[0][0].sid, '; '.join(f'{s.name}, features[*].geometry' for s, *_ in per), must=[x for _, k, u, _, _ in per for x in (k, u)], keep=True))
    for s, k, u, nl, keys in per[1:]:
        facts.append(Fact(f'In {s.name}, {n(nl)} of the {n(k)} features have a null geometry.', s.sid, f'{s.name}, features[*].geometry'))
    keys = sorted({x for *_, ks in per for x in ks})
    coordish = [x for x in keys if COORD.match(x.strip())]
    facts.append(Fact(f'Their properties ({", ".join(keys[:14])}) include {"no coordinate or address field" if not coordish else "the fields " + ", ".join(coordish)}, '
                      + ('so a map position cannot be recovered from the attributes either; the GeoJSON extension alone does not make them mappable.' if not coordish else
                         'which would have to be geocoded separately.'),
                      per[0][0].sid, f'{per[0][0].name}, features[*].properties', keep=True))
    if c.guide:
        text = ' '.join(read_text(c.guide.path).split())
        m = next((x for x in re.split(r'(?<=[.])\s*', text) if re.search(r'geometr', x, re.I)), '')
        if m:
            facts.append(Fact(f'The guide states: "{m.strip()}"', c.guide.sid, f'{c.guide.name}, sentence containing "geometries"', claim=m.strip()))
    return facts, ['null_geometry']
