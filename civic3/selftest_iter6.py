"""Contrôles sans modèle de la famille STATS19 (itération 6) sur un jeu SYNTHÉTIQUE écrit ici : autres forces de
police, autres codes, autres dates que ceux du concours. Les libellés sont lus dans un classeur de codes synthétique.
  python civic3\\selftest_iter6.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_stats19  # noqa: E402
import run  # noqa: E402
from selftest_iter4 import xlsx  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    codes = [('collision', 'police_force', 7, 'Northshire'), ('collision', 'police_force', 9, 'Southvale'),
             ('collision', 'day_of_week', 1, 'Sunday'), ('collision', 'day_of_week', 2, 'Monday'), ('collision', 'day_of_week', 3, 'Tuesday'),
             ('collision', 'day_of_week', 4, 'Wednesday'), ('collision', 'day_of_week', 5, 'Thursday'), ('collision', 'day_of_week', 6, 'Friday'),
             ('collision', 'day_of_week', 7, 'Saturday'), ('vehicle', 'vehicle_type', 9, 'Car'), ('vehicle', 'vehicle_type', 11, 'Bus or coach (17 or more pass seats)'),
             ('casualty', 'casualty_class', 1, 'Driver or rider'), ('casualty', 'casualty_class', 2, 'Passenger'), ('casualty', 'casualty_class', 3, 'Pedestrian'),
             ('casualty', 'casualty_type', 23, 'Electric motorcycle rider or passenger'), ('casualty', 'casualty_type', 23, 'Personal Powered Transporter')]
    rows = [(t, f, f'"{c}"', f'"{lab}"') for t, f, c, lab in codes]
    xlsx(src / 'SRC_cl__codes.xlsx', 'code_list', ['table', 'field name', 'code/format', 'label'], [tuple(x.strip('"') for x in r) for r in rows], empty_rows=0)
    # le classeur synthétique stocke tout en valeurs ; on réécrit les en-têtes attendus en chaînes
    coll = [('C1', 7, '06/01/2030', 1, '08:30'), ('C2', 7, '07/01/2030', 2, '15:10'), ('C3', 7, '05/01/2030', 7, '01:30'), ('C4', 9, '06/01/2030', 1, '10:00')]
    with (src / 'SRC_co__collision-2030.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['collision_index', 'police_force', 'date', 'day_of_week', 'time'])
        w.writerows(coll)
    with (src / 'SRC_ve__vehicle-2030.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['collision_index', 'vehicle_reference', 'vehicle_type', 'escooter_flag', 'age_of_driver'])
        w.writerows([('C1', 1, 11, 0, 50), ('C1', 2, 9, 0, 30), ('C2', 1, 11, 0, 44), ('C2', 2, 11, 0, 41), ('C4', 1, 9, 1, 20)])
    with (src / 'SRC_ca__casualty-2030.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['collision_index', 'vehicle_reference', 'casualty_reference', 'casualty_class', 'age_of_casualty', 'casualty_severity', 'casualty_type',
                    'casualty_injury_based', 'casualty_adjusted_severity_serious', 'escooter_flag'])
        w.writerows([('C1', 1, 1, 2, 0, 3, 11, 1, 0.25, 0), ('C1', 1, 2, 3, 12, 2, 0, 0, 0.5, 0), ('C1', 2, 3, 3, 40, 3, 0, 1, 0.1, 0),
                     ('C2', 1, 1, 2, 9, 1, 11, 1, 0, 0), ('C2', 2, 2, 3, -1, 3, 0, 0, 0.2, 0), ('C4', 1, 1, 1, 33, 3, 23, 1, 0.4, 1)])
    (src / 'SRC_an__Analysis.md').write_text('# Conventions\n\nThe child time-window screen is an explicit analytical scenario: recorded casualty age0–15 inclusive; '
                                             'Monday–Friday;08:00 inclusive to09:00 exclusive OR15:00 inclusive to16:00 exclusive. It is not a verified school-journey '
                                             'or term-time population.\n', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    allsrc = ['SRC_co', 'SRC_ve', 'SRC_ca', 'SRC_cl', 'SRC_an']
    qs = [('d-bus', 'For the Northshire area, how many collisions involved a bus or coach, and how many bus or coach vehicle records? I need the incident count separately.', 'Northshire bus review.'),
          ('d-pas', 'Among casualties associated with Northshire bus/coach vehicle records, how many were passengers? What percentage is that?', 'Northshire bus review.'),
          ('d-ped', 'Our slide says 2 pedestrian casualties. Is that everyone in a collision involving a bus, or everyone linked to the bus vehicle itself?', 'Northshire bus review.'),
          ('d-u16', 'For Northshire, how many casualties were under 16? Also give the numbers with age missing and age recorded as zero.', ''),
          ('d-win', 'Using the weekday time windows in the methods note, how many Northshire under-16 casualties fall in those windows, and how many collisions?', ''),
          ('d-dow', 'Can you check the day_of_week code against the actual calendar date across the collision file? How many disagree?', ''),
          ('d-t23', 'Someone filtered all casualties to casualty_type 23 and called it an e-scooter total. How many rows, and is the codebook enough?', ''),
          ('d-sun', 'For Northshire, how many collisions are dated Sunday between 00:00 inclusive and 02:00 exclusive? Should I move them into Saturday?', '')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, ctx in qs:
            w.writerow([qid, 'case', 'synthetic', text, ctx, json.dumps(allsrc)])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        data = build(tmp)
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        text, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            text[q.qid] = core.draft_answer(facts[q.qid])
        check('family_detected_by_headers', all(run.family_of(q) is fam_stats19 for q in qs))
        check('bus_incidents_and_vehicles', '2 2030 collisions involved a bus or coach' in text['d-bus'] and '3 bus or coach vehicle records' in text['d-bus'])
        check('linked_passengers', '2 of the 4 casualties associated with Northshire bus or coach vehicle records were passengers' in text['d-pas'] and '50.00%' in text['d-pas'])
        check('pedestrians_in_collision_vs_linked', 'there are 3 pedestrian casualties; 2 of them are linked' in text['d-ped'])
        check('age_zero_kept_missing_separate', '3 Northshire casualties were under 16' in text['d-u16'] and '1 have age missing (-1) and 1 have age recorded as 0' in text['d-u16'])
        check('windows_read_from_note_and_weekday_from_date', '1 Northshire under-16 casualties fall in the weekday windows' in text['d-win'] and '1 separate collisions' in text['d-win'])
        check('day_of_week_from_code_list', '0 of the 4 collision records in the file' in text['d-dow'])
        check('specification_dependent_code', 'selects 1 rows' in text['d-t23'] and 'lists code 23 twice' in text['d-t23'])
        check('sunday_by_calendar_date', '0 Northshire collisions are dated on a Sunday' in text['d-sun'])
        check('drafts_pass_their_own_checks', all(core.check_answer(text[k], by[k], facts[k])['ok'] for k in text if facts[k]))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
