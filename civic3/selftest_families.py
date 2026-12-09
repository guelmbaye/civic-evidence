"""Contrôles sans modèle des familles « arbres » et « courbes de charge » sur des jeux SYNTHÉTIQUES
écrits ici : autres libellés, autres codes, autres clients et autres règles que ceux du concours.
Vérifie que les règles sont lues dans le guide fourni et que les conclusions suivent les données.
  python civic3\\selftest_families.py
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
import fam_load  # noqa: E402
import fam_trees  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    band = []
    plan = [('A1', 'Weak (Many Defects)', '12 to 18m', 'OAK ROW', 'Quercus robur'), ('A2', 'Weak (Many Defects)', 'Over 18m', 'Oak Row', 'Quercus robur'),
            ('A3', 'Weak (Many Defects)', None, 'Elm Lane', 'Ulmus glabra'), ('A4', 'Sound (No Defects)', '12 to 18m', 'Elm Lane', 'Ulmus glabra'),
            ('A5', 'Weak (Many Defects)', '12 to 18m', 'Elm Lane', 'Empty Plot'), ('A5', None, '00 to 06m', None, 'Empty Plot'),
            ('A7', 'Weak (Many Defects)', 'Over 18m', 'Elm Lane', 'Ulmus glabra'), ('A8', 'Weak (Many Defects)', '12 to 18m', 'ASH WAY', 'Fraxinus excelsior'),
            ('A9', 'Sound (No Defects)', '06 to 12m', 'Oak Row', 'Unknown Broadleaf'), ('A10', 'Sound (No Defects)', '06 to 12m', 'oak row', 'Quercus robur')]
    for i, (id_, cond, h, street, sp) in enumerate(plan, 1):
        band.append({'_id': i, 'ID': id_, 'Age': 'Young (First third)' if i % 2 else 'Old (Final third)', 'Condition': cond, 'Proximity': None,
                     'BuildingNumber': None, 'Street': street, 'Area': None, 'StemDiameter': None, 'Spread': '4-8m (Diameter)' if i < 4 else None,
                     'Height': h, 'Species': sp})
    code = [{'_id': i, 'FID': i - 1, 'Tree_code': 900 + i, 'Tree_locn': 'x', 'Common_nam': nm, 'Site_name': site, 'Location': loc,
             'Act_height': ah, 'Height': hc, 'Act_spread': 1, 'Spread': 1, 'Trunk': 1, 'Age': 0}
            for i, (nm, site, loc, ah, hc) in enumerate([('Oak', 'North Field', 'Zone-East', 10, 2), ('Stump', 'North Field', 'Zone-East', 0, 0),
                                                         ('Oak', ' ', 'Zone-East', 14, 2), ('Empty pit', ' ', ' ', 0, 1), ('Ash', 'South Field', ' ', 31.5, 3),
                                                         ('Ash', 'South Field', 'Zone-West', 6, 1)], 1)]
    (src / 'SRC_b__Bands.json').write_text(json.dumps(band), encoding='utf-8')
    (src / 'SRC_c__Codes.json').write_text(json.dumps(code), encoding='utf-8')
    (src / 'SRC_g__Rules.md').write_text(
        '# Rules\n\nCount records unless asked for distinct source keys. Preserve literal IDs. Ignore English letter case when a question asks for street normalisation.\n\n'
        'The Poor-and-tall screening rule selects Condition exactly "Weak (Many Defects)", Height in "12 to 18m" or "Over 18m", and excludes Species exactly "Empty Plot". '
        'A record with unknown height does not satisfy a known height-band criterion; it is not a measured zero.\n\n'
        'For the lower-edge height calculation, use 0, 6, 12, 18 metres for the four DCC bands "00 to 06m", "06 to 12m", "12 to 18m", "Over 18m". '
        'This is a conservative band-bound calculation, not midpoint imputation or an observed mean.\n', encoding='utf-8')
    with (src / 'SRC_k__Costs.csv').open('w', encoding='utf-8', newline='') as f:
        csv.writer(f).writerows([['street', 'hypothetical_cost_credits'], ['oak row', 30], ['elm lane', 50], ['ash way', 15]])
    stamps = [f'2020-03-0{d} {h:02d}:{m:02d}:00' for d in (1, 2) for h in range(24) for m in (0, 15, 30, 45)]
    with (src / 'SRC_l__Load.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(['timestamp', 'MT_010', 'MT_020'])
        for i, s in enumerate(stamps):
            a = 0 if (s.startswith('2020-03-01') and s[11:13] in ('01', '02')) else 40 + (i % 8) * 2.5
            w.writerow([s, str(a).replace('.', ','), str(100 + (i % 5) * 12.5).replace('.', ',')])
    (src / 'SRC_m__Meta.json').write_text(json.dumps({'data': {'name': 'Loads2020', 'abstract': 'Consumption of 55 points/clients.', 'num_instances': 55,
                                                             'additional_info': {'summary': 'Data set has no missing values.\r\nValues are in kW of each 15 min. '
                                                                                            'To convert values in kWh values must be divided by 4.\r\nEach column represent one client. '
                                                                                            'Some clients were created after 2011. In these cases consumption were considered zero.\r\n'}}}), encoding='utf-8')
    man = [['Source_ID', 'File', 'Source_Set', 'Original_File', 'SHA256', 'Bytes']]
    for p in sorted(src.iterdir()):
        sid, name = p.name.split('__')
        man.append([sid, f'sources/{p.name}', 'Test', name, hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size])
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        csv.writer(f).writerows(man)
    T, C, G, K, L, M = 'SRC_b', 'SRC_c', 'SRC_g', 'SRC_k', 'SRC_l', 'SRC_m'
    qs = [('t-screen', 'Under the stated Poor-and-tall screening rule, how many DCC records qualify? How many of those have nonblank Street text?', [T, G]),
          ('t-top', 'Which street has the most Poor-and-tall screening records, and how many qualify? Does the street with the largest overall inventory win too?', [T, G]),
          ('t-pair', 'Using the hypothetical costs, which two streets cover the most Poor-and-tall screening records within 60 credits?', [T, K, G]),
          ('t-street', 'What is the total for Oak Row when we ignore letter case, and how is it split between the spellings?', [T, G]),
          ('t-noheight', 'How many Weak DCC records have no height band? Should the screen treat those as measured zero-height trees?', [T, G]),
          ('t-edge', 'Among DCC records with a height band, what mean do we get from the lower edges? Can the bands give a finite upper bound?', [T, G]),
          ('t-ids', 'How many DCC rows are there, how many distinct ID values, and how many rows would an ID-only deduplication discard?', [T, G]),
          ('t-area', 'For Zone-East, compare the raw Act_height mean with the mean after keeping strictly positive values. Does that identify the removed values as bad measurements?', [C, G]),
          ('t-max', 'What is the stored maximum Act_height and which Tree_code records attain it? Would we be justified in silently changing it to 3.15?', [C, G]),
          ('t-blank', 'Among DLR rows with blank Location text, are there any that still have a nonblank Site_name? Give the two counts.', [C, G]),
          ('l-energy', 'For MT_010, how much energy is represented by the rows labelled 2 March 2020? I need kWh.', [L, M]),
          ('l-cap', 'Would a 190 kW cap cover the combined reported power of MT_010 and MT_020 at every label on 2 March 2020? If not, give the largest excess.', [L, M]),
          ('l-zero', 'For MT_010 on 1 March 2020, how many rows are zero? Are all of them confined to time labels from 01:00 up to but not including 02:00?', [L, M]),
          ('l-tariff', 'Use MT_020 rows labelled 2 March 2020. Charge €0.10/kWh for labels before 06:00 and €0.30/kWh for all remaining labels. What is the total?', [L, M]),
          ('l-series', 'How many client series are in the CSV, and how many does the original dataset describe?', [L, M]),
          ('x-none', 'What is the capital of France?', [T, G])]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, s in qs:
            w.writerow([qid, 'case', 'urban_greenery', text, '', json.dumps(s)])
    return data, band, code, stamps


def main():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        data, band, code, stamps = build(tmp)
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        text, facts = {}, {}
        for q in qs:
            fam = run.family_of(q)
            facts[q.qid], _ = fam.facts_for(q) if fam else ([], [])
            text[q.qid] = core.draft_answer(facts[q.qid])
        check('families_detected_by_schema', run.family_of(by['t-screen']) is fam_trees and run.family_of(by['l-energy']) is fam_load)
        check('screen_rule_read_from_the_supplied_guide', '4 DCC records qualify' in text['t-screen'] and 'All 4 of them have nonblank Street text' in text['t-screen'])
        check('top_street_and_overall_comparison', 'Oak Row has the most Poor-and-tall screening records: 2 qualify' in text['t-top']
              and 'Yes: Oak Row is also the street with the largest overall inventory (4 records)' in text['t-top'])
        check('best_pair_under_question_cap', 'within 60 credits is Oak Row and Ash Way' in text['t-pair'] and 'cost 45 credits' in text['t-pair']
              and 'cover 3 Poor-and-tall' in text['t-pair'] and 'hypothetical' in text['t-pair'])
        check('street_spellings_split', 'Oak Row has 4 DCC records' in text['t-street'] and '2 spelled "Oak Row"' in text['t-street'] and '1 spelled "OAK ROW"' in text['t-street'])
        check('missing_height_by_cited_condition', '1 DCC records marked Weak have no Height band' in text['t-noheight'] and 'not a measured zero' in text['t-noheight'])
        vals = [{'00 to 06m': 0, '06 to 12m': 6, '12 to 18m': 12, 'Over 18m': 18}[r['Height']] for r in band if r['Height']]
        check('lower_edges_read_from_the_guide', f'lower edges is {core.rnd(sum(vals) / len(vals))} m' in text['t-edge'] and '"Over 18m" has no upper limit' in text['t-edge'])
        check('id_statistics', '10 rows and 9 distinct ID values; 1 ID values occur more than once' in text['t-ids'] and 'discard 1 rows' in text['t-ids'])
        check('positive_filter_and_caution', 'raw mean Act_height is 8.00 over all 3 records' in text['t-area'] and 'gives 12.00 over 2 records, so 1 records are removed' in text['t-area']
              and 'does not identify them as bad measurements' in text['t-area'])
        check('maximum_and_no_silent_change', 'maximum Act_height is 31.5, attained by Tree_code 905' in text['t-max'] and 'silently changing it to 3.15 is not justified' in text['t-max'])
        check('trim_aware_blank_counts', 'Among the 2 DLR rows with blank Location text, 1 still have a nonblank Site_name and 1 have both fields blank' in text['t-blank'])
        day2 = [i for i, s in enumerate(stamps) if s.startswith('2020-03-02')]
        a = [40 + (i % 8) * 2.5 for i in day2]
        b = [100 + (i % 5) * 12.5 for i in day2]
        check('energy_uses_publisher_divisor', f'represent {fam_load.f2(sum(a) / 4)} kWh' in text['l-energy'] and 'divided by 4' in text['l-energy'])
        comb = [x + y for x, y in zip(a, b)]
        check('cap_conclusion_follows_the_data', (text['l-cap'].startswith('No: a 190 kW cap') and f'largest excess is {fam_load.f2(max(comb) - 190)} kW' in text['l-cap'])
              if max(comb) > 190 else text['l-cap'].startswith('Yes'))
        check('zero_rows_and_window', 'MT_010 has 8 zero rows on 1 March 2020' in text['l-zero'] and 'No: only 4 of them fall from 01:00 up to but not including 02:00' in text['l-zero'])
        early = sum(v for i, v in zip(day2, b) if stamps[i][11:16] < '06:00') / 4
        late = sum(v for i, v in zip(day2, b) if stamps[i][11:16] >= '06:00') / 4
        check('tariff_uses_question_rates', f'the total is €{fam_load.f2(early * 0.10 + late * 0.30)}' in text['l-tariff'] and 'The 24 labels before 06:00' in text['l-tariff'])
        check('series_counts_from_file_and_metadata', 'has 2 client series' in text['l-series'] and '55 points/clients' in text['l-series'])
        check('unrelated_question_gets_no_fact', facts['x-none'] == [])
        check('every_fact_names_a_source_and_locator', all(f.sid and f.locator for fs in facts.values() for f in fs))
        check('drafts_pass_their_own_checks', all(core.check_answer(text[k], by[k], facts[k])['ok'] for k in text if facts[k]))
        code_ = run.main(['--data', str(data), '--out-dir', str(tmp / 'out'), '--no-model'])
        summ = json.loads((tmp / 'out' / 'summary.json').read_text(encoding='utf-8'))
        blocks = core.split_submission((tmp / 'out' / 'candidate_facts.md').read_text(encoding='utf-8'))[1]
        check('runner_passes_on_three_families', code_ == 0 and summ['answered'] == 15 and summ['no_facts'] == 1 and summ['source_mismatch'] == 0)
        check('evidence_lines_have_three_fields', all(l.count(' | ') == 2 for b_ in blocks.values() for l in b_.splitlines() if l.startswith('- ')))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
