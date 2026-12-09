"""Contrôles sans modèle de la famille GRDF (itération 21) sur des fichiers SYNTHÉTIQUES écrits ici : série mensuelle à
deux périmètres (grdf et un second), une année complète et des mois d'une autre année, un mois où corrigé - brut diffère
de la correction publiée ; tableau annuel à deux régions (accents et apostrophe), deux secteurs, deux années ; fiche
catalogue avec un autre changement de référence climatique. Cas négatifs : série sans triplet brut / corrigé / correction,
question sur les définitions de profils (PDF image).
  python civic3\\selftest_iter21.py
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
import fam_grdf  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


RAW = [30000, 25000, 20000, 15000, 10000, 8000, 7000, 6000, 9000, 14000, 22000, 28000]
PUB = [500, 4000, 2500, -1000, -600, -500, -100, 50, -1200, 800, -20, -300]


def monthly():
    head = ['mois_annee', 'annee', 'mois', 'version', 'date_d_integration', 'consommation_brute_grdf', 'consommation_brute_tigfh', 'consommation_corrigee_grdf',
            'consommation_corrigee_tigfh', 'correction_climatique_grdf', 'correction_climatique_tigfh', 'ratio_consommation_corrigee_consommation_brute_profil_p011_grdf']
    rows = []
    for m in range(12, 0, -1):                       # ordre non chronologique
        r, p = RAW[m - 1], PUB[m - 1]
        c = r + p + (1 if m == 3 else 0)
        rows.append([f'2029-{m:02d}-01', '2029', str(m), 'Définitive', f'2029-{m:02d}-10', str(r), '100', str(c), '101', str(p), '1', '1.01'])
    rows.append(['2030-01-01', '2030', '1', 'Provisoire', '2030-02-01', '31000', '90', '31400', '95', '400', '5', '1.02'])
    return ';'.join(head) + '\n' + '\n'.join(';'.join(r) for r in rows) + '\n'


def annual():
    head = 'annee_consommation;code_region_administrative;libelle_region_administrative;libelle_grand_secteur_activite;code_categorie;code_section_naf;nombre_points_de_livraison;consommation_annuelle_en_mwh'
    rows = ["2029;93;PROVENCE-ALPES-COTE D'AZUR;Résidentiel;RES;;1000000;9876543.21",
            "2029;93;PROVENCE-ALPES-COTE D'AZUR;Tertiaire;PRO;;50000;2000000",
            "2028;93;PROVENCE-ALPES-COTE D'AZUR;Résidentiel;RES;;980000;10000000",
            '2029;28;NORMANDIE;Résidentiel;RES;;400000;3000000',
            '2029;28;NORMANDIE;Industrie;ENT;C;100;500000']
    return '﻿' + head + '\n' + '\n'.join(rows) + '\n'


META = {'dataset_id': 'correction_climatique_grdf', 'metas': {'default': {'title': 'Indicateurs de correction climatique', 'description':
        "<p>Consommations mensuelles brutes et corrigées.</p><p>A partir de<b> janvier 2029</b>, le calcul de la correction climatique s'appuie sur la nouvelle "
        "référence climatique, mise à jour par Météo France pour la période 2001-2030.</p>"}}}


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    (src / 'SRC_gm__records.csv').write_text('﻿' + monthly(), encoding='utf-8')
    (src / 'SRC_ga__records.csv').write_text(annual(), encoding='utf-8')
    (src / 'SRC_gd__DatasetMetadata.json').write_text(json.dumps(META, ensure_ascii=False), encoding='utf-8')
    (src / 'SRC_gb__other.csv').write_text('mois_annee;consommation_brute_x;autre\n2029-01-01;5;6\n', encoding='utf-8')
    (src / 'SRC_gg__SourceGuide.txt').write_text('CSV and JSON are alternative exports.\n', encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    G = ['SRC_gm', 'SRC_ga', 'SRC_gd', 'SRC_gg']
    qs = [('rec', 'Can you reconcile the March 2029 row? Subtract raw consumption from corrected consumption, then compare with the published correction.', G),
          ('ref', 'Did GRDF change the reference climate around 2029? When, and what period is the new reference based on?', G),
          ('pp', "What was residential gas use per delivery point in Provence-Alpes-Côte d’Azur in 2029, in kWh?", G),
          ('chg', "Between 2028 and 2029 in Provence-Alpes-Côte d'Azur, did residential gas use per delivery point change at the same rate as total consumption?", G),
          ('ratio', 'Over 2029 as a whole, what percentage of raw GRDF consumption is the climate-corrected total? Use the annual totals.', G),
          ('jan', 'For January 2029, what does GRDF give for raw and climate-corrected consumption in GWh? How large is the adjustment as a percentage of raw?', G),
          ('big', 'Which month in 2029 has the biggest published climate correction in magnitude?', G),
          ('roll', 'Could you roll up all twelve months of 2029? Give raw and climate-corrected GRDF consumption in TWh, plus their difference in GWh.', G),
          ('cmp', "How does residential gas use per delivery point compare between Provence-Alpes-Côte d'Azur and Normandie in 2029? Use Normandie as the baseline.", G),
          ('prof', 'A bill shows 125 MWh for a customer marked P011. Does that combination make sense under the profile definitions?', G),
          ('part', 'Could you roll up all twelve months of 2030? Give raw and climate-corrected GRDF consumption in TWh.', G),
          ('neg', 'For January 2029, what does GRDF give for raw and climate-corrected consumption? How large is the adjustment as a percentage?',
           ['SRC_gb', 'SRC_gg'])]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text, srcs in qs:
            w.writerow([qid, 'case', 'buildings_energy', text, 'GRDF snapshots.', json.dumps(srcs)])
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
            F[q.qid], _ = fam.facts_for(q) if fam is fam_grdf else ([], [])
            T[q.qid] = core.draft_answer(F[q.qid]) if F[q.qid] else ''
        check('family_by_structure', all(FAM[k] is fam_grdf for k in ('rec', 'ref', 'pp', 'chg', 'ratio', 'jan', 'big', 'roll', 'cmp')))
        check('reconcile_mismatch', 'March 2029 (GRDF): corrected 22,501 - raw 20,000 = 2,501 GWh; the published correction is 2,500 GWh.' in T['rec']
              and 'Mismatch: 1 GWh' in T['rec'] and F['rec'][0].locator.endswith('row 11 (2029-03)'))
        check('reference_climate', 'from January 2029, GRDF calculates the climate correction against the new reference climate updated by Météo France for 2001-2030'
              in T['ref'])
        check('per_point_kwh', "PROVENCE-ALPES-COTE D'AZUR 2029, residential: 9,876,543.21 MWh / 1,000,000 delivery points = 9,876.5 kWh per delivery point." in T['pp'])
        check('per_point_change', 'per delivery point 10,204.1 to 9,876.5 kWh, -3.21%; total consumption 10,000,000 to 9,876,543.21 MWh, -1.23%.' in T['chg']
              and '(980,000 to 1,000,000, +2.04%)' in T['chg'] and T['chg'].count('No:') == 1)
        check('year_ratio', '2029 totals (12 months, GRDF): corrected 198,131 GWh / raw 194,000 GWh = 102.13%.' == T['ratio'])
        check('month_values', 'January 2029 (version "Définitive"): raw 30,000 GWh and climate-corrected 30,500 GWh on the GRDF network.' in T['jan']
              and 'The published correction is +500 GWh, 1.67% of raw.' in T['jan'])
        check('biggest_correction', T['big'].startswith('February 2029: +4,000 GWh') and 'upward' in T['big'])
        check('year_rollup', 'raw 194.00 TWh (194,000 GWh), climate-corrected 198.13 TWh (198,131 GWh); corrected minus raw = +4,131 GWh.' in T['roll']
              and 'add up to +4,130 GWh' in T['roll'])
        check('region_compare', "PROVENCE-ALPES-COTE D'AZUR 9,876,543.21 MWh / 1,000,000 points = 9.88 MWh per point; NORMANDIE 3,000,000 MWh / 400,000 = 7.50 MWh per point"
              in T['cmp'] and "is 31.69% higher than NORMANDIE (baseline)" in T['cmp'])
        check('profile_definitions_not_covered', FAM['prof'] is not fam_grdf)
        check('incomplete_year_not_covered', FAM['part'] is not fam_grdf)
        check('needs_monthly_triplet', FAM['neg'] is not fam_grdf)
        check('drafts_pass_their_own_checks', all(core.check_answer(T[k], by[k], F[k])['ok'] for k in T if F[k]))
        sz = core.shorten_evidence('## x\n\nA.\n\n### Evidence\n- S | f.csv, row 2 (2029-01) | one two three\n- S | f.csv, row 9 | four\n- T | g.json, x | five six\n',
                                   8, 20, 2, True, dedupe=True, per_source=True)
        check('one_line_per_source', sz.count('\n- S |') == 1 and '\n- T | x | five six' in sz and '| one two ...' in sz)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
