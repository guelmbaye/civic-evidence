"""Contrôles sans modèle de la famille « graphe de ville en SQLite » (itération 7) sur une base SYNTHÉTIQUE écrite ici :
autre projection (EPSG:3880, GK26), autres identifiants, autres rues, autre toit (pignon 10 m × 8 m, faîtage à +3 m, une
lucarne de 2 m² en plan), autres tags. Le point de référence WGS84 a été calculé à part avec pyproj.
  python civic3\\selftest_iter7.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_helsinki  # noqa: E402
import run  # noqa: E402

RESULTS = []
X0, Y0 = 26_500_000.0, 6_700_000.0
REF_LONLAT = (26.022402938173897, 60.412212439621804)      # pyproj EPSG:3880 -> EPSG:4326 de (26501234.5, 6700000.0)


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def pos(points):
    return ' '.join(f'{x!r} {y!r} {z!r}' for x, y, z in points + points[:1])


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    db = sqlite3.connect(src / 'SRC_gr__town_graph.sqlite')
    db.executescript('CREATE TABLE nodes (node_id TEXT PRIMARY KEY, original_id TEXT, labels_json TEXT NOT NULL, properties_json TEXT NOT NULL);'
                     'CREATE TABLE edges (edge_id TEXT PRIMARY KEY, start_node_id TEXT NOT NULL, end_node_id TEXT NOT NULL, relationship_type TEXT NOT NULL, properties_json TEXT NOT NULL);'
                     'CREATE TABLE projection_metadata (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);')
    nodes, edges = [], []

    def node(orig, labels, props):
        nid = f'n:{len(nodes)}'
        nodes.append((nid, orig, json.dumps(labels), json.dumps(props, ensure_ascii=False)))
        return nid

    def edge(s, e, t, props=None):
        edges.append((f'e:{len(edges)}', s, e, t, json.dumps(props or {})))

    def box(x0, y0, x1, y1, **kw):
        return dict(bbox_min_x=x0, bbox_min_y=y0, bbox_max_x=x1, bbox_max_y=y1, center_x=(x0 + x1) / 2, center_y=(y0 + y1) / 2, **kw)

    bid = lambda k: f'BID_{k * 8}-1111-2222-3333-444444444444'
    office = node(bid('a'), ['Entity', 'Building'], dict(id=bid('a'), katuosoite='Testikatu 5', highestroof=30.5, lowestroof=30.5, groundlevel=5.5,
                                                         measured_height=25.0, valmistunut='1999-03-01', creation_date='2015-02-02', integration_date='2015-06-06',
                                                         kerroksia=4.0, osm_building_levels='5', osm_shared=True,
                                                         location={'type': 'Point', 'coordinates': [X0 + 1234.5, Y0], 'crs': {'srid': 7203, 'name': 'cartesian'}},
                                                         **box(X0 + 1224.5, Y0 - 10, X0 + 1244.5, Y0 + 10)))
    b2 = node(bid('b'), ['Entity', 'Building'], dict(id=bid('b'), measured_height=10.0, **box(X0 + 100, Y0 + 100, X0 + 120, Y0 + 130)))
    b3 = node(bid('c'), ['Entity', 'Building'], dict(id=bid('c'), measured_height=13.0, **box(X0 + 2000, Y0 + 50, X0 + 2010, Y0 + 58)))
    node(bid('b') + '__dup__1', ['Entity', 'Building'], dict(id=bid('b') + '__dup__1', source_gml_id=bid('b'), measured_height=11.0, **box(X0 + 100, Y0 + 100, X0 + 120, Y0 + 130)))
    node(bid('e'), ['Entity', 'Building'], dict(id=bid('e'), **box(X0 - 500, Y0 - 400, X0 - 480, Y0 - 380)))
    node('part-1', ['Entity', 'BuildingPart'], dict(id='part-1', measured_height=99.0))
    roof = node(bid('f'), ['Entity', 'Building'], dict(id=bid('f'), measured_height=9.0, **box(X0 + 300, Y0 + 300, X0 + 310, Y0 + 308)))
    node('ds', ['Dataset'], dict(id='ds', crs='urn:ogc:drf:crs:EPSG::3880', **box(X0 + 2000, Y0 + 50, X0 + 2010, Y0 + 58)))
    o1 = node('osm:relation/77', ['Entity', 'OsmFeature', 'OsmBuilding'], dict(id='osm:relation/77', name='Kauppa', osm_building_levels='5'))
    o2 = node('osm:way/78', ['Entity', 'OsmFeature', 'OsmBuilding'], dict(id='osm:way/78'))
    o3 = node('osm:node/79', ['Entity', 'OsmFeature', 'OsmPOI'], dict(id='osm:node/79', osm_amenity='cafe'))
    edge(office, o1, 'ENRICHED_BY', dict(is_primary=False, match_type='1:n', jaccard=0.31))
    edge(b2, o1, 'ENRICHED_BY', dict(is_primary=True, match_type='1:n', jaccard=0.6))
    edge(b3, o2, 'ENRICHED_BY', dict(is_primary=True, match_type='1:1', jaccard=0.9))
    edge(b3, o3, 'ENRICHED_BY', dict(is_primary=False, match_type='poi', jaccard=0.0))
    for i, nm in enumerate(['Alpha Street'] * 3 + ['Beta Road']):
        node(f'osm:way/{500 + i}', ['Entity', 'OsmFeature', 'OsmRoad'], dict(id=f'osm:way/{500 + i}', osm_type='way', name=nm, osm_highway='residential', source='osm:land-300101.osm'))
    node('osm:way/510', ['Entity', 'OsmFeature', 'OsmRoad'], dict(id='osm:way/510', osm_type='way', osm_railway='tram', source='osm:land-300101.osm'))
    for i, hw in enumerate(['street_lamp', 'street_lamp', 'crossing']):
        node(f'osm:node/{600 + i}', ['Entity', 'OsmFeature', 'OsmRoad'], dict(id=f'osm:node/{600 + i}', osm_type='node', osm_highway=hw, source='osm:land-300101.osm'))
    node('osm:relation/650', ['Entity', 'OsmFeature', 'OsmRoad'], dict(id='osm:relation/650', osm_type='relation', source='osm:land-300101.osm'))
    node('osm:relation/900', ['Entity', 'OsmFeature', 'OsmVegetation'], dict(id='osm:relation/900', osm_type='relation', osm_leisure='park', osm_operator='Testin eläintarha',
                                                                             other_tags='{"type": "multipolygon"}', matched=False, unmatched_reason='no_pykci_type',
                                                                             **box(X0, Y0, X0 + 200, Y0 + 150)))
    node('osm:relation/901', ['Entity', 'OsmFeature', 'OsmVegetation'], dict(id='osm:relation/901', osm_type='relation', osm_natural='wood',
                                                                             other_tags='{"access": "yes", "type": "multipolygon"}', **box(X0, Y0, X0 + 50, Y0 + 40)))
    node('osm:way/902', ['Entity', 'OsmFeature', 'OsmVegetation'], dict(id='osm:way/902', osm_type='way', osm_natural='scrub'))
    node('osm:relation/950', ['Entity', 'OsmFeature', 'OsmPOI'], dict(id='osm:relation/950', osm_type='relation', osm_amenity='bicycle_parking', matched=False,
                                                                     unmatched_reason='no_containing_building',
                                                                     other_tags='{"bicycle_parking": "shed", "capacity": "8", "covered": "yes", "fee": "yes"}',
                                                                     location={'type': 'Point', 'coordinates': [X0 + 1234.5 + 300, Y0 - 400], 'crs': {'srid': 7203}},
                                                                     center_x=X0 + 1534.5, center_y=Y0 - 400))
    # toit à deux pans : 10 m (x) × 8 m (y), faîtage en y = 4 à +3 m ; lucarne carrée de 1 m² (en plan) dans le pan sud
    x, y, z = X0 + 300, Y0 + 300, 20.0
    south = [(x, y, z), (x + 10, y, z), (x + 10, y + 4, z + 3), (x, y + 4, z + 3)]
    north = [(x, y + 8, z), (x, y + 4, z + 3), (x + 10, y + 4, z + 3), (x + 10, y + 8, z)]
    hole = [(x + 4, y + 1, z + 0.75), (x + 4, y + 2, z + 1.5), (x + 6, y + 2, z + 1.5), (x + 6, y + 1, z + 0.75)]
    for k, (ring, inner, orient) in enumerate([(south, hole, '180.0'), (north, None, '0.0')]):
        bs = node(f'{bid("f")}_face{k}-aaaa_2', ['Entity', 'BoundarySurface'], dict(surface_type='RoofSurface', lod='2', area='50.1', roofpitch='53.1', rooforientation=orient))
        edge(roof, bs, 'HAS_BOUNDARY')
        pg = node(f'{bid("f")}_face{k}_poly', ['Entity', 'GeometryPolygon'], {})
        edge(bs, pg, 'HAS_POLYGON')
        rg = node(f'{bid("f")}_face{k}_ext', ['GeometryRing'], dict(pos_list=pos(ring), srs_dimension='3'))
        edge(pg, rg, 'HAS_EXTERIOR_RING')
        if inner:
            hr = node(f'{bid("f")}_face{k}_int', ['GeometryRing'], dict(pos_list=pos(inner), srs_dimension='3'))
            edge(pg, hr, 'HAS_INTERIOR_RING')
    wall = node(f'{bid("f")}_wall_2', ['Entity', 'BoundarySurface'], dict(surface_type='WallSurface', lod='2', area='80.0'))
    edge(roof, wall, 'HAS_BOUNDARY')
    db.executemany('INSERT INTO nodes VALUES (?,?,?,?)', nodes)
    db.executemany('INSERT INTO edges VALUES (?,?,?,?,?)', edges)
    db.executemany('INSERT INTO projection_metadata VALUES (?,?)', [('source_crs', json.dumps('EPSG:3880')), ('licence', json.dumps('ODbL 1.0'))])
    db.commit()
    db.close()
    (src / 'SRC_gd__Guide.md').write_text('# Reading the town graph\n\nRead nodes(node_id, original_id, labels_json, properties_json). Exact label membership matters: '
                                          'Building and BuildingPart are different labels. Use distinct endpoints when counting objects. The schema does not make every '
                                          'join one-to-one. Missing properties are not zero or negative observations. OSM fee=no describes no fee, not live availability. '
                                          'Keep original stored field values even if a requested calculation uses a different explicit definition.\n', encoding='utf-8')
    (src / 'SRC_at__Attribution.md').write_text('# Attribution and licence\n\nCopyright OpenStreetMap contributors. Source extract: land-300101.osm.pbf, 1 January 2030.\n',
                                                encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    office_ctx = f'Town building {bid("a")}, Testikatu 5. Projected coordinates use EPSG:3880 metres.'
    roof_ctx = f'Building {bid("f")}; LoD2 RoofSurface geometry only. Coordinates use EPSG:3880 metres.'
    inv_ctx = 'The building inventory means exact Building-labelled nodes; normalised IDs use source_gml_id when present, otherwise id.'
    road_ctx = 'The road inventory means records with the exact OsmRoad label.'
    veg_ctx = 'Exact OsmVegetation label; OSM relations 900 and 901. Bounding-box areas in hectares.'
    poi_ctx = 'OSM relation 950, id osm:relation/950. Distance to the Testikatu 5 office means 2D distance between stored centres in EPSG:3880.'
    qs = [('t-road', 'Can I call the OsmRoad record count the number of separate roads? Give a counterexample.', road_ctx),
          ('t-split', 'Could you break the OsmRoad inventory down into OSM nodes, ways and relations?', road_ctx),
          ('t-lamp', 'How many OsmRoad node records are tagged street_lamp in this extract?', road_ctx),
          ('t-count', 'I need a headline count: how many Building records, and how many original CityGML IDs?', inv_ctx),
          ('t-share', 'How many Building records have at least one OSM enrichment link, and what percentage is that?', inv_ctx),
          ('t-join', 'The enrichment join gives me 4 rows. Separate links, Building records and OSM objects.', inv_ctx),
          ('t-mean', 'What is the average recorded building height, leaving unknown heights out?', inv_ctx),
          ('t-bbox', 'Can I use the Dataset node bounding box to fit every Building record?', inv_ctx),
          ('t-height', 'The sheet has 30.5 by the roof. Is that the height above ground? What should I use?', office_ctx),
          ('t-pin', 'Give me a longitude/latitude pin for the stored centre.', office_ctx),
          ('t-shared', 'Is the linked OSM object exclusive or shared? How many Building records point to it?', office_ctx),
          ('t-done', 'Was the building completed in 2015? What completion date is recorded?', office_ctx),
          ('t-floors', 'Should I describe this as a four-storey or a five-storey building?', office_ctx),
          ('t-roof', 'How much roof surface do we have, calculated from the 3D coordinates?', roof_ctx),
          ('t-plan', 'If I measure the roof faces from above, what area do I get and how much does that understate the sloping area?', roof_ctx),
          ('t-tilt', 'What tilt do the two roof planes have? Can I copy roofpitch?', roof_ctx),
          ('t-kwp', 'Assume panels use 40% of the roof surface at 200 Wp per square metre. What peak capacity in kWp?', roof_ctx),
          ('t-veg', 'How many records are in the vegetation inventory?', veg_ctx),
          ('t-acc', 'For relation 901, what access is tagged? Is it legally protected?', veg_ctx),
          ('t-park', 'Relation 900 is marked as a park. Can we advertise it as an unrestricted public park?', veg_ctx),
          ('t-ha', 'What are the bounding-rectangle areas of relations 900 and 901 in hectares?', veg_ctx),
          ('t-dist', 'How far is this parking object from our office centre in a straight line?', poi_ctx),
          ('t-brief', 'We have 10 people cycling and need parking that is free of charge and covered. Which parts of the brief does it meet or fail?', poi_ctx),
          ('t-del', 'It says matched=false. Should we delete it as a nonexistent parking location?', poi_ctx)]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, ctx in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps(['SRC_at', 'SRC_gr', 'SRC_gd'])])
    return data


def main():
    lon, lat = fam_helsinki.tm_to_lonlat(26501234.5, 6700000.0, *fam_helsinki.epsg_params(3880)[1:])
    check('gk26_inverse_matches_reference', abs(lon - REF_LONLAT[0]) < 1e-8 and abs(lat - REF_LONLAT[1]) < 1e-8)
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        text, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            text[q.qid] = core.draft_answer(facts[q.qid])
        T = text
        check('family_detected_by_schema', all(run.family_of(q) is fam_helsinki for q in qs))
        check('road_counterexample_from_names', 'Alpha Street is stored as 3 separate OsmRoad way records' in T['t-road'] and '1 way records tagged as railways' in T['t-road'])
        check('road_split_by_type', 'The 9 OsmRoad records split into 3 OSM nodes, 5 OSM ways and 1 OSM relations' in T['t-split'])
        check('tag_count_and_extract_date', '2 OsmRoad node records are tagged highway=street_lamp' in T['t-lamp'] and '1 January 2030' in T['t-lamp'])
        check('exact_label_and_normalised_ids', 'There are 6 Building records' in T['t-count'] and 'represent 5 original CityGML IDs' in T['t-count'])
        check('distinct_buildings_share', '3 of the 6 CityGML Building records' in T['t-share'] and '50.00%' in T['t-share'])
        check('join_links_buildings_objects', 'The join has 4 links' in T['t-join'] and '3 distinct CityGML Building records' in T['t-join'] and '3 distinct OSM objects' in T['t-join'])
        check('mean_height_skips_missing', 'is 13.60 m, over the 5 Building records' in T['t-mean'] and '1 Building records have no measured_height' in T['t-mean'])
        check('dataset_bbox_one_building', 'only 1 fits inside it' in T['t-bbox'] and bid_c() in T['t-bbox'] and '26499500' in T['t-bbox'])
        check('elevation_not_height', 'No: 30.5 is not a height above ground' in T['t-height'] and 'measured_height = 25 m' in T['t-height'])
        check('pin_converted_from_gk26', f'{REF_LONLAT[0]:.6f}, {REF_LONLAT[1]:.6f}' in T['t-pin'] and 'ETRS89 / GK26FIN' in T['t-pin'])
        check('shared_object_two_buildings', 'It is shared, not exclusive' in T['t-shared'] and '2 CityGML Building records point to osm:relation/77' in T['t-shared'])
        check('completion_vs_processing_dates', 'valmistunut = 1999-03-01' in T['t-done'] and 'creation_date = 2015-02-02 and integration_date = 2015-06-06' in T['t-done'])
        check('storeys_city_vs_osm', 'Describe it as four-storey' in T['t-floors'] and 'if five storeys is quoted' in T['t-floors'])
        check('roof_area_minus_hole', 'have 97.5 m² of sloping surface' in T['t-roof'] and 'add to 100.2 m²' in T['t-roof'])
        check('roof_plan_and_understatement', 'cover 78.0 m²' in T['t-plan'] and 'which is 20.0% of it' in T['t-plan'])
        check('tilt_from_normal_not_roofpitch', 'is 36.9° (36.87°)' in T['t-tilt'] and 'which is 53.1 on both faces' in T['t-tilt'] and 'measured from the vertical' in T['t-tilt'])
        check('kwp_from_question_parameters', 'peak capacity of 7.80 kWp' in T['t-kwp'])
        check('vegetation_records_not_trees', '3 records with the exact OsmVegetation label' in T['t-veg'] and 'must not be presented as a number of trees' in T['t-veg'])
        check('access_not_protection', 'is tagged access=yes' in T['t-acc'] and 'does not establish' in T['t-acc'])
        check('park_operator_zoo', 'osm_operator = "Testin eläintarha" (a zoo)' in T['t-park'] and 'no access, fee or opening_hours tag' in T['t-park'])
        check('bbox_hectares', 'relation 900 spans 200.0 m by 150.0 m, 3.00 ha' in T['t-ha'] and 'relation 901 spans 50.0 m by 40.0 m, 0.20 ha' in T['t-ha'])
        check('office_found_by_address_distance', 'is 500.0 m' in T['t-dist'] and 'not a walking distance' in T['t-dist'])
        check('brief_fee_fails_cover_meets', 'capacity = 8, which does not cover 10 cyclists' in T['t-brief'] and 'fee = yes, which fails' in T['t-brief']
              and 'covered = yes, which meets' in T['t-brief'])
        check('unmatched_is_not_absent', 'No, do not delete it' in T['t-del'] and 'evidence of a mapped parking location' in T['t-del'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


def bid_c():
    return 'BID_cccccccc-1111-2222-3333-444444444444'


if __name__ == '__main__':
    sys.exit(main())
