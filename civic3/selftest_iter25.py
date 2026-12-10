"""Contrôles sans modèle de l'itération 25 : affirmations de preuve réduites à leurs valeurs (core.numeric_claim, paliers de
taille) et famille des planches de cartes d'assurance incendie (textes seuls), sur des fichiers SYNTHÉTIQUES écrits ici :
notes sans espaces après la ponctuation, autre ville, autre date, sans note de provenance, copyright égal à la date, questions
qui demandent l'image (non couvertes), note sans « fire-insurance map » (non couverte).
  python civic3\\selftest_iter25.py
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
import fam_sanborn  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


ANALYSIS = ('# Analysis conventions\n\nThese are historical March1902fire-insurance map sheets,not a current municipal survey. Use this edition\'s own key '
            'for colours,numbers,roof marks. A symbol or mapped use is not current condition,ownership,legal access or an energy/vegetation measurement. '
            'The scale exercise assumes2.5inches measured on the original printed map at its own stated scale,not physical inches on a resized display. '
            'Use1internationalfoot=0.3048metres exactly.\n')
PROV = ('# Provenance\n\nOriginal work:Example Map Company,Testville,Pine County,Oregon,March1902. Original edition has six sheets;this packet '
        'provides two.\n')


def build(tmp: Path):
    data = tmp / 'data'
    src = data / 'sources'
    src.mkdir(parents=True)
    (src / 'SRC_i1__sheet-1.jpg').write_bytes(b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9')
    (src / 'SRC_a1__Analysis.md').write_text(ANALYSIS, encoding='utf-8')
    (src / 'SRC_p1__SourceGuide.md').write_text(PROV, encoding='utf-8')
    (src / 'SRC_a2__Notes.md').write_text(ANALYSIS.replace('fire-insurance map', 'street plan'), encoding='utf-8')
    man = []
    for f in sorted(src.iterdir()):
        sid, name = f.name.split('__', 1)
        man.append({'Source_ID': sid, 'File': f'sources/{f.name}', 'Original_File': name, 'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(man[0]))
        w.writeheader()
        w.writerows(man)
    A = ['SRC_i1', 'SRC_a1', 'SRC_p1']
    qs = [('date', A, 'The copyright line says 1899, but I need the date of the Testville map. Which month and year should I use?'),
          ('date_same', A, 'The copyright line says 1902. What is the date of the map, month and year?'),
          ('date_noprov', ['SRC_i1', 'SRC_a1'], 'The copyright line says 1899, but I need the date of the map. Which month and year should I use?'),
          ('route', A, 'Could I route a present-day cycle shortcut through the blank yard behind the mill because it is uncoloured?'),
          ('scale', A, 'Suppose a line measures 2.5 inches on the original printed map at its stated scale. How far is that in feet and metres? '
                       'Would 2.5 inches on a resized screen image give the same guarantee?'),
          ('green', A, 'I was going to count green-filled buildings as green space. Could that give park or tree-cover totals?'),
          ('storeys', A, 'What storey counts are shown for the mill and the hotel?'),
          ('nomap', ['SRC_i1', 'SRC_a2', 'SRC_p1'], 'Could I route a present-day cycle shortcut through the blank yard?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, sids, text in qs:
            w.writerow([qid, 'case', 'transport', text, 'Historical sheets.', json.dumps(sids)])
    return data


def main():
    nc = core.numeric_claim
    check('numeric_claim_values', nc('count is 677 and adjusted 734.04 (3,647 rows), change +57.04', 40) == '677; 734.04; 3,647; +57.04')
    check('numeric_claim_skips_ids_and_digits', nc('vic:rail:BON_LI2 mode 5 page=13 SRC_ab12 took 60 s', 40) == '60')
    check('numeric_claim_dates_times_percent', nc('on 2026-02-14 at 25:10:00, 32.47% and -3.98%', 40) == '2026-02-14; 25:10:00; 32.47%; -3.98%')
    check('numeric_claim_cap', nc('values 1,000 and 2,000 and 3,000', 12) == '1,000; 2,000' and nc('values 1,000 and 2,000', 11) == '1,000')
    b = ('## x\n\nAnswer.\n\n### Evidence\n- SRC_a | file.csv, column total | The total is 1,234 of 5,678 rows.\n'
         '- SRC_a | file.csv, other | Repeated source line 99.\n- SRC_b | guide.txt, rule | No: the guide forbids it.\n')
    s = core.shorten_evidence(b, 6, 14, 2, True, dedupe=True, per_source=True, numeric=16)
    lines = [ln for ln in s.split('\n') if ln.startswith('- ')]
    check('numeric_evidence_lines', lines == ['- SRC_a | column total | 1,234; 5,678', '- SRC_b | rule | the ...'])
    steps = core.SHRINK_STEPS
    i20 = steps.index((20, 30, 3, True, True, True))
    check('numeric_steps_follow_text_steps', all(len(x) == 8 for x in steps[i20 + 1:-1]) and len(steps[-1]) == 6
          and [x[7] for x in steps[i20 + 1:-1]] == sorted([x[7] for x in steps[i20 + 1:-1]], reverse=True))
    with tempfile.TemporaryDirectory() as t:
        data = build(Path(t))
        qs, man = core.load_questions(data)
        by = {q.qid: q for q in qs}
        TX, F, FAM = {}, {}, {}
        for q in qs:
            fam = run.family_of(q)
            FAM[q.qid] = fam
            F[q.qid] = fam.facts_for(q)[0] if fam is fam_sanborn else []
            TX[q.qid] = core.draft_answer(F[q.qid]) if F[q.qid] else ''
        for k in TX:
            print(f'  {k}: {TX[k]}')
        check('edition_date_from_provenance', TX['date'].startswith('Use March 1902: the source guide gives the original work as Example Map Company, '
                                                                   'Testville, Pine County, Oregon, March 1902.') and 'The 1899 copyright line' in TX['date'])
        check('copyright_equal_no_contrast', TX['date_same'].startswith('Use March 1902') and 'copyright line is not' not in TX['date_same'])
        check('edition_date_from_analysis', TX['date_noprov'].startswith('Use March 1902: the analysis note dates these sheets to March 1902.'))
        check('present_use_no', TX['route'].startswith('No: these are historical March 1902 fire-insurance map sheets'))
        check('scale_partial_and_no', '2.5 inches times the scale printed' in TX['scale'] and 'No: the exercise holds only for 2.5 inches' in TX['scale']
              and '0.3048 m exactly' in TX['scale'])
        check('green_no', TX['green'].startswith('No: a fill colour is a symbol'))
        check('image_question_not_covered', FAM['storeys'] is not fam_sanborn)
        check('other_note_not_covered', FAM['nomap'] is not fam_sanborn)
        check('drafts_pass_their_own_checks', all(core.check_answer(TX[k], by[k], F[k])['ok'] for k in TX if F[k]))
    ok_n = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok_n == len(RESULTS) else "FAIL"} {ok_n}/{len(RESULTS)}')
    return 0 if ok_n == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
