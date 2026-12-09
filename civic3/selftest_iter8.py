"""Contrôles sans modèle de la famille « GTFS en fichiers séparés » (itération 8) sur un flux SYNTHÉTIQUE écrit ici :
autre gare (Testville), autres identifiants, autres temps de parcours, année 2030 et une arrivée nocturne le jour du
passage à l'heure d'hiver australienne (7 avril 2030), pour éprouver aussi le repli horaire sans base zoneinfo.
  python civic3\\selftest_iter8.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_gtfsdir  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def write(path, head, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL)
        w.writerow(head)
        w.writerows(rows)


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    write(src / 'SRC_ag__agency.txt', ['agency_id', 'agency_name', 'agency_url', 'agency_timezone', 'agency_lang', 'agency_fare_url'],
          [['9', 'Test Transit', 'https://example.org', 'Australia/Melbourne', 'EN', 'https://example.org/fares?x=1']])
    st = ['stop_id', 'stop_name', 'stop_lat', 'stop_lon', 'stop_url', 'location_type', 'parent_station', 'wheelchair_boarding', 'level_id', 'platform_code']
    write(src / 'SRC_st__stops.txt', st, [
        ['1001', 'Testville Station', '-37.80000000', '145.00000000', '', '', 'vic:rail:TST', '2', 'Level -1', '1'],
        ['1002', 'Testville Station', '-37.80010000', '145.00000000', '', '', 'vic:rail:TST', '2', 'Level -1', '2'],
        ['2001', 'Testville Rail Replacement Bus Stop', '-37.80100000', '145.00000000', '', '', 'vic:rail:TST', '1', 'Level 0', 'Replacement bus'],
        ['vic:rail:TST', 'Testville Railway Station', '-37.80005000', '145.00005000', '', '1', '', '0', '', ''],
        ['vic:rail:TST_EN1', 'Main Rd', '-37.80000000', '145.00080000', '', '2', 'vic:rail:TST', '1', 'Level 0', ''],
        ['vic:rail:TST_EN2', 'High St', '-37.80030000', '145.00000000', '', '2', 'vic:rail:TST', '1', 'Level 0', ''],
        ['vic:rail:TST_BR1', 'Bike & Ride', '-37.80040000', '145.00060000', '', '3', 'vic:rail:TST', '', 'Level 0', ''],
        ['vic:rail:TST_LI2', 'Lift 2', '-37.80020000', '145.00020000', '', '3', 'vic:rail:TST', '', 'Level 0', ''],
        ['vic:rail:TST_CN1', 'Concourse', '-37.80300000', '145.00300000', '', '3', 'vic:rail:TST', '', 'Level -1', ''],
        ['vic:rail:TST_KR1', 'Kiss & Ride', '-37.80400000', '145.00400000', '', '3', 'vic:rail:TST', '', 'Level 0', ''],
        ['vic:rail:OTH', 'Otherton Railway Station', '-37.90000000', '145.10000000', '', '1', '', '1', '', ''],
        ['vic:rail:OTH_LI1', 'Lift 1', '-37.90010000', '145.10010000', '', '', 'vic:rail:OTH', '', 'Level 0', '']])
    write(src / 'SRC_pw__pathways.txt', ['pathway_id', 'from_stop_id', 'to_stop_id', 'pathway_mode', 'is_bidirectional', 'traversal_time'], [
        ['p1', '1001', 'vic:rail:TST_EN1', '1', '0', '20'], ['p2', 'vic:rail:TST_EN1', '1001', '2', '1', '30'],
        ['p3', 'vic:rail:TST_EN1', 'vic:rail:TST_BR1', '1', '1', '40'], ['p4', 'vic:rail:TST_BR1', 'vic:rail:TST_LI2', '1', '1', '50'],
        ['p5', 'vic:rail:TST_LI2', '1001', '5', '1', '70'], ['p6', 'vic:rail:TST_EN2', 'vic:rail:TST_CN1', '2', '1', '25'],
        ['p7', 'vic:rail:TST_CN1', '1001', '4', '1', '35'], ['p8', 'vic:rail:TST_BR1', 'vic:rail:TST_KR1', '1', '1', '0']])
    write(src / 'SRC_lv__levels.txt', ['level_id', 'level_index', 'level_name'], [['Level 0', '0', ''], ['Level -1', '-1', '']])
    cal = ['service_id', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday', 'start_date', 'end_date']
    write(src / 'SRC_ca__calendar.txt', cal, [['WK', '1', '1', '1', '1', '1', '0', '0', '20300101', '20301231'],
                                             ['SA', '0', '0', '0', '0', '0', '1', '0', '20300101', '20300630']])
    write(src / 'SRC_cd__calendar_dates.txt', ['service_id', 'date', 'exception_type'], [['WK', '20301225', '2']])
    write(src / 'SRC_rt__routes.txt', ['route_id', 'agency_id', 'route_short_name', 'route_long_name', 'route_type', 'route_color', 'route_text_color'],
          [['tst:R1:', '', 'Testline', 'Testline Line', '400', '', ''], ['tst:R1-R:', '', 'Replacement Bus', 'Testline Line', '400', '', ''],
           ['tst:R2:', '', 'Spare', 'Spare Line', '400', '', '']])
    write(src / 'SRC_tr__trips.txt', ['route_id', 'service_id', 'trip_id', 'shape_id', 'trip_headsign', 'direction_id', 'block_id', 'wheelchair_accessible', 'bikes_allowed'],
          [['tst:R1:', 'WK', 'WK1', 'S1', 'Testville', '0', 'B7', '1', '1'], ['tst:R1:', 'WK', 'WK2', 'S1', 'Away', '1', 'B7', '1', '1'],
           ['tst:R1-R:', 'WK', 'WK-R-BUS1', 'S2', 'Away', '1', '', '1', '2'], ['tst:R1:', 'SA', 'SA-NIGHT', 'S1', 'Testville', '0', '', '1', '2'],
           ['tst:R1:', 'SA', 'SA-DAY', 'S1', 'Testville', '0', '', '1', '1']])
    write(src / 'SRC_sx__stop_times.txt', ['trip_id', 'arrival_time', 'departure_time', 'stop_id', 'stop_sequence', 'stop_headsign', 'pickup_type', 'drop_off_type', 'shape_dist_traveled'],
          [['WK1', '09:30:00', '09:30:00', '1002', '1', '', '0', '0', '0'], ['WK1', '10:00:00', '10:00:00', '1001', '2', '', '0', '0', '10'],
           ['WK2', '10:03:00', '10:03:00', '1001', '1', '', '0', '0', '0'], ['WK2', '10:40:00', '10:40:00', '1002', '2', '', '0', '0', '10'],
           ['SA-NIGHT', '23:50:00', '23:50:00', '1002', '1', '', '0', '0', '0'], ['SA-NIGHT', '25:10:00', '25:10:00', '1001', '2', '', '0', '0', '10'],
           ['SA-DAY', '12:00:00', '12:00:00', '1002', '1', '', '0', '0', '0'], ['SA-DAY', '12:30:00', '12:30:00', '1001', '2', '', '0', '0', '10']])
    write(src / 'SRC_tf__transfers.txt', ['from_stop_id', 'to_stop_id', 'from_route_id', 'to_route_id', 'from_trip_id', 'to_trip_id', 'transfer_type', 'min_transfer_time'],
          [['1001', '1001', 'tst:R1:', 'tst:R1:', 'WK1', 'WK2', '4', ''], ['1002', '1002', 'tst:R1:', 'tst:R1:', 'WK2', 'WK1', '4', '']])
    write(src / 'SRC_sh__shapes.txt', ['shape_id', 'shape_pt_lat', 'shape_pt_lon', 'shape_pt_sequence', 'shape_dist_traveled'],
          [['S1', '-37.8', '145.0', '1', '0'], ['S1', '-37.81', '145.0', '2', '1'], ['S1', '-37.82', '145.0', '3', '2'],
           ['S2', '-37.8', '145.0', '1', '0'], ['S2', '-37.85', '145.0', '2', '5']])
    (src / 'SRC_gd__ReadingGuide.txt').write_text(
        'Reading conventions: Apply weekday/service windows, then calendar-date additions/removals. Hours beyond24 extend the same service day. '
        'Location types0/blank,1,2,3 mean stop/platform,station,entrance,generic node. A child boarding flag0/blank inherits its parent where specified. '
        'Empty numeric fields are not zero. Level indices order levels and do not measure height. Study assumptions: use directed links, reversing only '
        'bidirectional records. Our hypothetical model without stairs permits1,5,6,7; it uses native traversal seconds, including0. Model routes are not '
        'physical-accessibility or real-time guarantees.\n', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    base = ('Supplied synthetic GTFS snapshot; dates are in 2030. The step-free model permits modes 1, 5, 6 and 7; the unrestricted model permits all modes. '
            'Excluding lifts removes mode 5. ')
    dctx = base + 'Testville: platform 1, stop 1001; Main Rd entrance vic:rail:TST_EN1. Use the step-free model unless stated otherwise.'
    fctx = base + 'Testville: Main Rd entrance vic:rail:TST_EN1 to platform 1, stop 1001. Other entrances: High St vic:rail:TST_EN2.'
    gctx = base + 'Testville: platform 1, stop 1001. Compare all entrance/exit records of its parent station.'
    rctx = base + 'Radius centre: stop 1001.'
    octx = base + 'Overnight case: trip SA-NIGHT, service day Saturday 6 April 2030; destination Testville Station, stop 1001.'
    vctx = base + 'Through pair: WK1 → WK2 at Testville.'
    qs = [('t-dir', 'Can I use the same route time going from platform 1 out to Main Rd and coming back? Give the minimum in each direction.', dctx),
          ('t-bi', 'Our developer made every pathway bidirectional and now gets a 20-second return. By how many seconds does that understate the correct modelled return?', dctx),
          ('t-walk', 'Someone calls the return via BR1 and lift LI2 a walking-only route. Which leg disproves that?', dctx),
          ('t-zero', 'Our graph loader drops links whose traversal_time is zero. How many source links would that remove?', base),
          ('t-min', 'What is the minimum modelled time from the specified Main Rd entrance to platform 1, first without mode restrictions and then using our model without stairs?', fctx),
          ('t-late', 'For a hypothetical 10:00:00 departure, use our model without stairs and add a 20-second boarding buffer. What total time budget is required, and what is the latest start?', fctx),
          ('t-nolift', 'Starting from our model without stairs, what happens to the route if we also exclude all lift links? Can that result alone establish that the station is closed?', fctx),
          ('t-flag', 'High St is marked accessible. Does the supplied graph give us a route without stairs from that entrance to platform 1?', fctx),
          ('t-close', 'Which entrance is closest to platform 1 in a straight line? Give the distance in metres.', gctx),
          ('t-fast', 'I want the fastest modelled route without stairs to platform 1, rather than the closest entrance on a map. Which entrance wins?', gctx),
          ('t-radius', 'Within 50 metres of Testville platform 1, how many location records are there in total, how many are stop/platform-coded, and how many station keys remain?', rctx),
          ('t-level', "Testville's Main Rd entrance is on level index 0 and platform 1 on index -1. What is the absolute difference, and can we call it a one-metre drop?", base),
          ('t-bike', 'How many active trips on 2 January prohibit bicycles?', base),
          ('t-xmas', 'For Christmas Day, how many scheduled trip IDs are active after exceptions? Also show the count using the ordinary weekday flags and ignoring exceptions.', base),
          ('t-end', 'What is the latest end date in calendar.txt? Does that mean every route runs on every date up to then?', base),
          ('t-inherit', 'The Otherton Lift 1 record has no wheelchair_boarding value. Should I label it inaccessible, or look at its parent?', base),
          ('t-kids', "Testville's station-level flag is 0. Does that settle access for all its stops? Check the two rail platforms and the replacement-bus stop.", base),
          ('t-local', 'The destination time says 25:10. What calendar date and local clock time should I tell someone meeting this train?', octx),
          ('t-utc', 'My colleague needs that arrival in UTC. What UTC date and time corresponds to the destination row?', octx),
          ('t-day', 'A colleague filtered for Sunday services to find that arrival. Which service day should they check instead?', octx),
          ('t-dur', 'How long is the scheduled end-to-end trip in seconds? Does its arrival fall on the following calendar date?', octx),
          ('t-pair', 'For the selected through pair, does the feed let the rider remain on board? How much scheduled time separates the incoming arrival and onward departure?', vctx),
          ('t-mtt', 'The selected transfer has an empty min_transfer_time. Does that declare a zero-second walking transfer?', vctx),
          ('t-route', 'Can I keep only route_type=400 to remove replacement buses? How many replacement-bus route records would slip through?', base),
          ('t-shapes', 'How many coordinate records and distinct shape IDs are in shapes.txt?', base),
          ('t-stops', 'Could you break down stops.txt into stop/platform-coded rows, stations, entrances and generic nodes?', base),
          ('t-fare', 'Can we calculate a ticket price from this snapshot alone? Is the fare URL a pricing table?', base),
          ('t-rt', 'Does this feed confirm that a train will actually arrive at its scheduled time?', base)]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, ctx in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps([m['Source_ID'] for m in man])])
    return data


def main():
    # repli horaire : même décalage que zoneinfo autour des changements d'heure australiens
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo('Australia/Melbourne')
        zi = True
    except Exception:
        zi = False
    probes = [datetime(2030, 4, 7, 1, 10), datetime(2030, 4, 7, 3, 30), datetime(2030, 10, 6, 1, 30), datetime(2030, 10, 6, 3, 30), datetime(2026, 11, 8, 3, 49),
              datetime(2026, 6, 1, 12, 0)]
    if zi:
        from zoneinfo import ZoneInfo
        ok = True
        for p in probes:
            z = p.replace(tzinfo=ZoneInfo('Australia/Melbourne')).utcoffset().total_seconds() / 3600
            r = fam_gtfsdir.rule_offset('Australia/Melbourne', p)
            ok &= (z == r[0])
        check('fallback_rule_matches_zoneinfo', ok)
    else:
        check('fallback_rule_matches_zoneinfo', fam_gtfsdir.rule_offset('Australia/Melbourne', datetime(2030, 4, 7, 1, 10))[0] == 11)
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            T[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_headers', all(run.family_of(q) is fam_gtfsdir for q in qs))
        check('directed_link_not_reversed', 'is 20 seconds, but coming back takes 160 seconds' in T['t-dir'])
        check('all_bidirectional_understates', 'by 140 seconds' in T['t-bi'] and 'takes 160 seconds' in T['t-bi'])
        check('lift_leg_disproves_walking_only', 'pathway_mode 5 (lift)' in T['t-walk'] and 'traversal_time of 70 seconds' in T['t-walk'])
        check('zero_link_counted_and_kept', 'would remove 1 of the 8 source pathway records' in T['t-zero'] and 'should keep it' in T['t-zero'])
        check('unrestricted_and_step_free', 'is 30 seconds without mode restrictions and 160 seconds with our model without stairs' in T['t-min'])
        check('budget_and_latest_start', 'budget is 180 seconds' in T['t-late'] and 'latest start at the entrance is therefore 09:57:00' in T['t-late'])
        check('no_route_without_lifts', 'finds no route' in T['t-nolift'] and 'cannot establish that the real station is closed' in T['t-nolift'])
        check('entrance_flag_vs_graph', T['t-flag'].startswith('No') and 'vic:rail:TST_EN2' in T['t-flag'] and 'wheelchair_boarding = 1' in T['t-flag'])
        check('closest_entrance_geodesic', 'is vic:rail:TST_EN2 (High St), 33.' in T['t-close'])
        check('fastest_entrance_differs', 'vic:rail:TST_EN1 (Main Rd) wins' in T['t-fast'] and 'takes 160 seconds' in T['t-fast'])
        check('radius_counts', 'there are 5 location records in total, 2 of them stop/platform-coded' in T['t-radius'] and 'to 1 station key' in T['t-radius'])
        check('level_index_not_metres', 'is 1.' in T['t-level'] and 'cannot be called a 1-metre drop' in T['t-level'])
        check('bikes_on_active_day', '1 of the 3 trips active on Wednesday 2 January 2030' in T['t-bike'] and '2 bike-prohibited records' in T['t-bike'])
        check('exception_removes_christmas', '0 scheduled trip IDs are active after exceptions' in T['t-xmas'] and 'would give 3 (WK)' in T['t-xmas'])
        check('calendar_end_and_routes', '20301231' in T['t-end'] and '1 of the 3 route records have no trips' in T['t-end'] and '()' not in T['t-end'])
        check('blank_child_inherits_parent', 'inherits 1' in T['t-inherit'] and 'vic:rail:OTH' in T['t-inherit'])
        check('explicit_child_flags', '1001 (platform 1) = 2' in T['t-kids'] and '2001 (Testville Rail Replacement Bus Stop) = 1' in T['t-kids'])
        check('overnight_local_time', 'Sunday 7 April 2030 at 01:10' in T['t-local'])
        check('overnight_utc_daylight', '2030-04-06 14:10 UTC' in T['t-utc'] and 'UTC+11:00 (daylight saving time)' in T['t-utc'])
        check('service_day_saturday', 'Saturday 6 April 2030' in T['t-day'] and 'is active on it' in T['t-day'])
        check('trip_duration_next_day', '4,800 seconds' in T['t-dur'] and 'Yes: the arrival time 25:10:00' in T['t-dur'])
        check('through_pair_in_seat', T['t-pair'].startswith('Yes') and '180 seconds' in T['t-pair'] and 'block_id B7' in T['t-pair'])
        check('empty_min_transfer_not_zero', 'missing value, not zero' in T['t-mtt'] and 'All 2 rows' in T['t-mtt'])
        check('route_type_filter', 'All 1 replacement-bus route records slip through' in T['t-route'])
        check('shapes_counts', '5 coordinate records for 2 distinct shape IDs' in T['t-shapes'])
        check('stops_breakdown', 'stops.txt has 12 rows: 4 stop/platform-coded rows' in T['t-stops'] and '2 stations' in T['t-stops'] and '4 generic nodes' in T['t-stops'])
        check('fares_absent', 'cannot give a ticket price' in T['t-fare'] and 'https://example.org/fares)' in T['t-fare'])
        check('static_schedule', 'static schedule' in T['t-rt'])
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], facts[k])['ok'] for k in T if facts[k]))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
