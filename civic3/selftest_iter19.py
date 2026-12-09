"""Contrôles sans modèle des familles de l'itération 19 sur des fichiers SYNTHÉTIQUES écrits ici :
- certificats : trois instantanés (2030, 2031, 2033) d'autres bâtiments, un ID qui change, une valeur égale à cet ID dans
  une autre colonne, une note précédente vide, un numéro de série de date, un guide de conventions et une fiche CKAN ;
- relevé mensuel : autres années, « Febuary », une ligne de totaux fausse pour une année, une dernière année partielle ;
- plan de plantation : colonnes aux noms neutres et dans un autre ordre (reconnaissance par les identités), CSV et JSON.
Cas négatifs : un instantané seul, un tableau mensuel sans ligne de totaux, une série dont le cumul ne se vérifie pas.
  python civic3\\selftest_iter19.py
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
import fam_certs  # noqa: E402
import fam_monthly  # noqa: E402
import fam_plan  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


HEAD = 'ID,Building,Current Rating,Total m²,kgCO2 indicator,Heating kWh/m²/yr,Electricity kWh/m²/yr,Typical Building kWh/m²/yr,Next Rating Indicator,Valid Until,SEAI Number,Previous Rating'
# nom: (ID par année, surface, [(chauffage, électricité, note) par année])
B = {'Town Hall': ((501, 77, 501), 10000, [(100.00, 200.00, 'D1'), (90.00, 210.00, 'D1'), (80.00, 190.00, 'C3')]),
     'River Pool': ((12, 12, 12), 500, [(900.00, 300.00, 'E1'), (950.00, 320.00, 'E1'), (1000.00, 400.00, 'E2')]),
     'North Library': ((30, 30, 30), 2000, [(150.00, 100.00, 'C1'), (140.00, 120.00, 'C2'), (130.00, 180.00, 'D2')]),
     'East Depot': ((44, 44, 44), 1500, [(60.00, 50.00, 'B2'), (55.00, 45.00, 'B2'), (50.00, 40.00, 'B1')])}
EXTRA = [(70, 'Harbour Gym', 600, 300.00, 150.00, 'C2', 'C1'), (71, 'West Station', 77, 210.00, 90.00, 'D1', '')]
YEARS = ('2030', '2031', '2033')
SERIAL = {'2030': 47000, '2031': 47365, '2033': 48095}


def cert_csv(k):
    y = YEARS[k]
    lines = [HEAD]
    for n, (ids, a, vals) in B.items():
        h, e, r = vals[k]
        lines.append(f'{ids[k]},{n},{r},{a},{(h + e) / 4:.2f},{h:.2f},{e:.2f},500,75,{SERIAL[y]},9000{k}{ids[k]},{r}')
    if k == 2:
        for i, n, a, h, e, r, p in EXTRA:
            lines.append(f'{i},{n},{r},{a},{(h + e) / 4:.2f},{h:.2f},{e:.2f},500,75,{SERIAL[y]},9{i},{p}')
    return '\n'.join(lines) + '\n'


GUIDE = ('# Calculation conventions\n\nUse the named frozen snapshots. Building names are exact unique strings within each supplied certificate snapshot. '
         'For an annualised energy proxy, multiply the listed floor area in m² by the listed heating and/or electricity intensity. Percentage change uses '
         'the earlier stated period as denominator.\n\nFor this exercise only, interpret numeric Valid Until values using the convention: calendar date = '
         '1899-12-30 plus the numeric number of days.\n\nDo not infer missing units, geometries or field definitions merely from a title.\n')
META = {'success': True, 'result': {'name': 'test-certs', 'resources': [
    {'name': 'Certs 2033', 'description': 'Certificates 2033'},
    {'name': 'Certs 2031', 'description': 'Annual Test Council certificates 2031 for all Council buildings regularly visited by the public'}]}}

MONTHLY = (',2015,2016,2017,2018\nJanuary,100,110,120,130\nFebuary,200,210,220,230\nMarch,300,310,320,330\nApril,400,410,420,\nMay,500,510,520,\n'
           'June,600,610,650,\nJuly,700,710,720,\nAugust,800,810,820,\nSeptember,900,910,920,\nOctober,1000,1010,1020,\nNovember,1100,1110,1120,\n'
           'December,1200,1210,1220,\nTotals,7800,7920,8100,\n')
LEGACY = {'success': True, 'result': {'notes': 'Gas and electricity readings from the Test Offices. The readings are available monthly from March 2016 and '
                                               'every 15 minutes from 2017.', 'resources': [{'name': 'monthly'}]}}
PLAN_CSV = 'kind;cumul;year;removed;planted;net\nobs;1000;2019;-50;1050;1000\nobs;3000;2020;-100;2100;2000\nobs;6500;2021;-20;3520;3500\nobs;12500;2022;-5;6005;6000\n'
PLAN_JSON = [{'kind': 'obs', 'year': '2019', 'cumul': 1000, 'net': 1000, 'planted': 1050, 'removed': -50},
             {'kind': 'obs', 'year': '2020', 'cumul': 3000, 'net': 2000, 'planted': 2100, 'removed': -100},
             {'kind': 'obs', 'year': '2021', 'cumul': 6500, 'net': 3500, 'planted': 3520, 'removed': -20},
             {'kind': 'obs', 'year': '2022', 'cumul': 12500, 'net': 6000, 'planted': 6005, 'removed': -5}]
PLAN_GUIDE = ('Test tree programme. Annual planting/removal counts are flows; the cumulative net column is a stock\naccumulated since 2019. '
              'CSV and JSON encode the same entries.\n')
BAD_PLAN = 'kind;cumul;year;removed;planted;net\nobs;1000;2019;-50;1050;1000\nobs;2500;2020;-100;2100;2000\nobs;6500;2021;-20;3520;3500\n'


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    for k, y in enumerate(YEARS):
        (src / f'SRC_c{k}__certificates-{y}.csv').write_text(cert_csv(k), encoding='utf-8')
    (src / 'SRC_cg__Analysis.md').write_text(GUIDE, encoding='utf-8')
    (src / 'SRC_cm__certificate-metadata.json').write_text(json.dumps(META), encoding='utf-8')
    (src / 'SRC_mo__historic-monthly.csv').write_text(MONTHLY, encoding='utf-8')
    (src / 'SRC_mn__historic-nototal.csv').write_text(MONTHLY.replace('Totals,7800,7920,8100,\n', ''), encoding='utf-8')
    (src / 'SRC_ml__legacy-metadata.json').write_text(json.dumps(LEGACY), encoding='utf-8')
    (src / 'SRC_pc__records.csv').write_text('﻿' + PLAN_CSV, encoding='utf-8')
    (src / 'SRC_pj__records.json').write_text(json.dumps(PLAN_JSON), encoding='utf-8')
    (src / 'SRC_pg__SourceGuide.txt').write_text(PLAN_GUIDE, encoding='utf-8')
    (src / 'SRC_pb__records-bad.csv').write_text(BAD_PLAN, encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    C3, C2 = ['SRC_c0', 'SRC_c1', 'SRC_c2', 'SRC_cg'], ['SRC_c1', 'SRC_c2', 'SRC_cg']
    MO, PL = ['SRC_mo', 'SRC_ml', 'SRC_cg'], ['SRC_pj', 'SRC_pc', 'SRC_pg']
    qs = [('join', 'I joined these files on ID and now Town Hall looks like a station. What IDs does Town Hall have in the three snapshots, and what is wrong?', C3),
          ('count', 'How many buildings are listed in each year, how many appear in all three, and can we call the extra entries newly built?', C3 + ['SRC_cm']),
          ('prev', 'Which 2033 entry has no Previous Rating value? Does that establish this is its first certificate?', C2),
          ('valid', 'The 2033 file has 48095 under Valid Until. Using the stated convention, what calendar date is that?', C2),
          ('co2', 'Town Hall has 67.50 in the 2033 “kgCO2 indicator” column. Can I publish that as tonnes of annual emissions?', C2),
          ('rate', 'What happened at North Library between 2031 and 2033? Give the two current ratings and the change in electricity intensity.', C2),
          ('chg', 'Put a number on the change at Town Hall between 2030 and 2033 with the heating-plus-electricity annualised proxy. Would that demonstrate a '
                  'retrofit saving?', C3),
          ('avg', 'For 2031 and 2033, calculate the simple building average and the floor-area-weighted average for the common buildings. Same story?', C3),
          ('coh', 'Has energy use gone up since the 2031 file? Compare the annualised heating-plus-electricity proxy using every listed row, then only buildings '
                  'present in all three files, to 2033.', C3),
          ('cut', 'Suppose every listed building could cut electricity use by the same 20%. Which 2033 building offers the largest annualised reduction? Is it '
                  'also the highest-intensity building?', C3),
          ('heat', 'In the 2033 snapshot, River Pool tops the heating-intensity column. Between it and Town Hall, which has the larger annualised heating proxy?', C3),
          ('single', 'How many buildings are listed in each year, and how many appear in all three?', ['SRC_c2', 'SRC_cg']),
          ('full', 'The catalogue description says monthly readings are available from March 2016. Does this CSV nevertheless contain a full 2015 column?', MO),
          ('tot', 'Please check its 2017 total by adding the months. What is the recomputed total, and does it agree with the Totals row?', MO),
          ('peak', 'Did the highest monthly entry stay in the same month from 2015 to 2016? Name each peak month and its value.', MO),
          ('mco2', 'Can I turn the old CSV’s 2016 total straight into tonnes of CO2?', MO),
          ('part', 'How many months are populated in 2018, which months are blank, and can we report its sum as a full-year reduction against 2017?', MO),
          ('same', 'Compare January through March in 2017 and 2018. Give the two subtotals and the percentage change relative to 2017.', MO),
          ('nototal', 'Please check its 2017 total by adding the months. Does it agree with the Totals row?', ['SRC_mn', 'SRC_ml']),
          ('hyp', 'For a hypothetical next period, start with the published 2022 cumulative net figure, then add 2,000 plantings and 600 removals. Would it pass '
                  'a 14,000 benchmark?', PL),
          ('sum', 'Across the published entries, what are the total plantings, total removals and net addition?', PL),
          ('cum', 'Someone has added every cumulative column entry to get the net gain. What single published figure should we use instead?', PL),
          ('rec', 'How much did the cumulative net total go up between the 2020 and 2022 entries? Reconcile that with the intervening annual entries.', PL),
          ('bench', 'Using 10,000 as our benchmark, where does the published 2022 cumulative entry stand? Give the percentage and the number above or below.', PL),
          ('one', 'For 2020, how many trees were planted, how many were removed, and what was the net addition?', PL),
          ('badplan', 'For 2020, how many trees were planted, how many were removed, and what was the net addition?', ['SRC_pb', 'SRC_pg'])]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, srcs in qs:
            w.writerow([qid, 'case', 'buildings_energy', text, 'Supplied snapshots; conventions apply.', json.dumps(srcs)])
    return data


def main():
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        T, F, FAM = {}, {}, {}
        for q in qs:
            fam = run.family_of(q)
            FAM[q.qid] = fam
            F[q.qid], _ = fam.facts_for(q) if fam in (fam_certs, fam_monthly, fam_plan) else ([], [])
            T[q.qid] = core.draft_answer(F[q.qid]) if F[q.qid] else ''
        # certificats
        check('cert_family_by_structure', all(FAM[k] is fam_certs for k in ('join', 'count', 'prev', 'valid', 'co2', 'rate', 'chg', 'avg', 'coh', 'cut', 'heat')))
        check('id_join', 'Town Hall has ID 501 in 2030, 77 in 2031, 501 in 2033.' in T['join'] and "that value appears only as West Station's Total m²" in T['join']
              and 'exact Building name' in T['join'])
        check('listing_counts', '4 in 2030, 4 in 2031, 6 in 2033; 4 appear in all 3 files' in T['count'] and '1 of the 2 carry a Previous Rating' in T['count']
              and 'regularly visited by the public' in T['count'])
        check('no_previous', T['prev'].startswith('West Station is the only 2033 entry with an empty Previous Rating (row 7, ID 71).') and 'absent from the 2031' in T['prev'])
        check('valid_until', '48095 = 1899-12-30 plus 48095 days = 2031-09-04' in T['valid'] and 'No: 2033 labels the snapshot' in T['valid'])
        check('co2_unit', T['co2'].startswith('No to both: Town Hall shows 67.50 under "kgCO2 indicator" in 2033 (row 2)') and 'forbid inferring' in T['co2'])
        check('rating_change', 'current rating C2 in 2031 and D2 in 2033; electricity intensity 120.00 to 180.00 kWh/m²/yr, +60.00 (+50.00%)' in T['rate']
              and '180.00 × 2000 m² = 360,000.00 kWh' in T['rate'])
        check('building_change', '2030 10000 × (100.00 + 200.00) = 3,000,000.00 kWh' in T['chg'] and '2033: 10000 × (80.00 + 190.00) = 2,700,000.00 kWh; change -10.00%'
              in T['chg'] and 'retrofit' in T['chg'])
        # 2031 commun : simple (210+320+120+45)/4 = 173.75 ; pondéré (2 100 000+160 000+240 000+67 500)/14 000 = 183.39
        # 2033 commun : simple (190+400+180+40)/4 = 202.50 ; pondéré (1 900 000+200 000+360 000+60 000)/14 000 = 180.00
        check('averages', '2031 simple mean 173.75, floor-area-weighted mean 183.39' in T['avg'] and '2033: simple 202.50 (+16.55%), weighted 180.00 (-1.85%)' in T['avg']
              and T['avg'].endswith('so the cohort as a whole did not.'))
        # tous : 2031 = 3 000 000 + 635 000 + 520 000 + 150 000 = 4 305 000 ; 2033 = 2 700 000 + 700 000 + 620 000 + 135 000 + 270 000 + 23 100 = 4 448 100
        check('cohort_change', '4,305,000.00 kWh (4 rows, 2031) to 4,448,100.00 kWh (6 rows, 2033), +3.32%' in T['coh'] and '4,305,000.00 to 4,155,000.00 kWh, -3.48%'
              in T['coh'] and 'the 2 buildings added' in T['coh'])
        check('uniform_cut', T['cut'].startswith('Town Hall: 0.20 × 10000 m² × 190.00 kWh/m²/yr = 380,000.00 kWh a year') and 'River Pool is, at 400.00' in T['cut']
              and 'its cut is 40,000.00 kWh' in T['cut'])
        check('heat_compare', 'River Pool: 1000.00 kWh/m²/yr × 500 m² = 500,000.00 kWh; Town Hall: 80.00 kWh/m²/yr × 10000 m² = 800,000.00 kWh' in T['heat']
              and 'Town Hall has the larger annualised heating proxy, although River Pool tops' in T['heat'])
        check('single_snapshot_not_covered', FAM['single'] is not fam_certs)
        # relevé mensuel
        check('monthly_full_column', T['full'].startswith('Yes: the 2015 column has 12 populated months summing to 7,800, matching its Totals row')
              and 'available monthly from March 2016' in T['full'])
        check('monthly_total_mismatch', 'add up to 8,070; the Totals row shows 8,100, so they differ by 30.' in T['tot'])
        check('monthly_peak', '2015 peak: December (1,200); 2016 peak: December (1,210). Yes: the peak stayed in the same month.' == T['peak'])
        check('monthly_co2', T['mco2'].startswith('No: the table gives the 2016 total (7,920) with no unit') and 'gas/electricity split' in T['mco2'])
        check('monthly_partial', '2018: 3 months populated (January, February and March' not in T['part'] and '2018: 3 months populated (January to March, sum 690); 9 '
              'blank (April to December).' in T['part'] and 'against 2017' in T['part'])
        check('monthly_same_months', 'January to March: 660 in 2017 and 690 in 2018, a change of +4.55% relative to 2017.' == T['same'])
        check('monthly_needs_totals_row', FAM['nototal'] is not fam_monthly)
        # plan
        check('plan_hypothetical', '12,500 (published 2022 cumulative net) + 2,000 - 600 = 13,900 trees. No: that would be 100 below the 14,000 benchmark' in T['hyp'])
        check('plan_totals', 'Across the 4 entries 2019-2022: 12,675 planted (gross) and 175 removed, a net addition of 12,500.' in T['sum'])
        check('plan_cumulative_sum', 'Use the latest cumulative entry, 12,500 for 2022, not the sum of the column (23,000).' in T['cum'] and 'stock accumulated since 2019'
              in T['cum'])
        check('plan_reconcile', 'rose from 3,000 (2020) to 12,500 (2022), up 9,500.' in T['rec'] and '3,500 (2021) + 6,000 (2022) = 9,500 annual net, which reconciles exactly.'
              in T['rec'])
        check('plan_benchmark', T['bench'] == 'The published 2022 cumulative net entry is 12,500: 125.00% of 10,000, 2,500 above it.')
        check('plan_one_year', T['one'] == '2020: 2,100 planted and 100 removed (stored as -100 in the table), a net addition of 2,000.')
        check('plan_identities_required', FAM['badplan'] is not fam_plan)
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], F[k])['ok'] for k in T if F[k]))
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
