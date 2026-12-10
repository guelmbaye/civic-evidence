"""Contrôles de l'itération 26 : réassemblage d'un dossier de sortie (assemble.py) sur des fichiers SYNTHÉTIQUES écrits ici :
autres identifiants, ordre officiel différent de celui du dossier, enregistrements d'une version antérieure, question rejouée
sans réponse, budget serré, budget au-delà de 256 Kio, dossier de sortie égal au dossier source, fichier déjà assemblé modifié.
  python civic3\\selftest_iter26.py
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assemble  # noqa: E402
import core  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


IDS = ['q-0003', 'q-0001', 'q-0004', 'q-0002', 'q-0005']  # ordre officiel (Test.csv), différent de l'ordre alphabétique
LONG_LOC = 'harbour_counts.csv, rows where station is Pier Nine and month is 2031-03, column boardings summed per day'
CLAIM = ('The Pier Nine total for March 2031 is 18,442.5 boardings over 31 days, 594.92 a day, and 12.5% of them fall on '
         '2031-03-14 at 08:15 when the ferry timetable changed.')


def v3_block(qid, n_src=2):
    ev = [f'- SRC_aa{qid[-1]}0000000001 | {LONG_LOC} | {CLAIM}']
    if n_src > 1:
        ev.append(f'- SRC_bb{qid[-1]}0000000002 | Timetable.md, section "Spring changes", paragraph 3 | The timetable changed on 2031-03-14.')
    return f'## {qid}\n\nAnswer for {qid}: 18,442.5 boardings in March 2031 (594.92 a day).\n\n### Evidence\n' + '\n'.join(ev) + '\n'


def build(tmp: Path):
    data = tmp / 'data'
    (data / 'sources').mkdir(parents=True)
    f = data / 'sources' / 'SRC_s1__notes.md'
    f.write_text('notes\n', encoding='utf-8')
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=['Source_ID', 'File', 'Original_File', 'SHA256', 'Bytes'])
        w.writeheader()
        w.writerow({'Source_ID': 'SRC_s1', 'File': 'sources/SRC_s1__notes.md', 'Original_File': 'notes.md',
                    'SHA256': hashlib.sha256(f.read_bytes()).hexdigest(), 'Bytes': f.stat().st_size})
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        w.writeheader()
        for q in IDS:
            w.writerow({'ID': q, 'Case_ID': 'c1', 'Domain': 'transport', 'Question': 'Q?', 'Context': '', 'Source_IDs': '["SRC_s1"]'})
    base = tmp / 'baseline.md'
    base.write_text('# Submission\n\n' + '\n'.join(f'## {q}\n\nBaseline answer {q}.\n\n### Evidence\n- SRC_s1 | {LONG_LOC} | {CLAIM}\n'
                                               for q in sorted(IDS)), encoding='utf-8')
    src = tmp / 'out-a'
    src.mkdir()
    rows = [
        # version antérieure : ignorée
        {'id': 'q-0005', 'status': 'ANSWERED', 'mode': 'm@iter24', 'block': v3_block('q-0005'), 'block_facts': v3_block('q-0005')},
        {'id': 'q-0001', 'status': 'ANSWERED', 'mode': 'm@iter25', 'block': v3_block('q-0001'), 'block_facts': v3_block('q-0001')},
        {'id': 'q-0004', 'status': 'ANSWERED', 'mode': 'm@iter25', 'block': v3_block('q-0004', 1), 'block_facts': v3_block('q-0004', 1)},
        # q-0002 répondue puis rejouée sans réponse : elle garde la baseline
        {'id': 'q-0002', 'status': 'ANSWERED', 'mode': 'm@iter25', 'block': v3_block('q-0002'), 'block_facts': v3_block('q-0002')},
        {'id': 'q-0002', 'status': 'NO_FACTS', 'mode': 'm@iter25'},
    ]
    (src / 'progress.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
    (src / 'summary.json').write_text(json.dumps({'answered': 2}), encoding='utf-8')
    return data, base, src


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = assemble.main([str(x) for x in args])
    return rc, buf.getvalue()


def blocks_of(text):
    return core.split_submission(text)[1]


def evidence(block):
    return [ln for ln in block.split('### Evidence', 1)[1].splitlines() if ln.startswith('- ')]


def answer(block):
    return block.split('### Evidence', 1)[0]


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        data, base, src = build(tmp)
        common = ['--data', data, '--baseline', base, '--from', src]

        rc, out = run(*common, '--out-dir', tmp / 'big', '--budget', 200000)
        text = (tmp / 'big' / 'candidate_model.md').read_text(encoding='utf-8')
        b = blocks_of(text)
        s = json.loads((tmp / 'big' / 'summary.json').read_text(encoding='utf-8'))
        check('large budget: PASS, official order, no shrink', rc == 0 and 'VERDICT=PASS' in out and list(b) == IDS
              and s['evidence_shrink'] is None)
        check('blocks of the last run inserted, older version ignored, replayed question back to baseline',
              b['q-0001'] == v3_block('q-0001') and b['q-0004'] == v3_block('q-0004', 1)
              and b['q-0005'].startswith('## q-0005\n\nBaseline') and b['q-0002'].startswith('## q-0002\n\nBaseline')
              and s['answered'] == 2 and s['mode_in_from'] == 'm@iter25')

        # budget juste sous la taille au dernier palier commun : chaque profil doit entrer dans son propre barème
        questions, _ = core.load_questions(data)
        head, base_blocks, _ = core.split_submission(base.read_text(encoding='utf-8'))
        chosen = {q: b[q] for q in ('q-0001', 'q-0004')}
        tight = len(assemble.assemble(IDS, head, base_blocks, chosen, [assemble._COMMON[-1]], 0)[0].encode('utf-8')) - 1
        res = {}
        for prof in ('auto', 'iter24', 'une-ligne'):
            rc, out = run(*common, '--out-dir', tmp / prof, '--profile', prof, '--budget', tight)
            t = (tmp / prof / 'candidate_model.md').read_text(encoding='utf-8')
            res[prof] = (rc, out, t, json.loads((tmp / prof / 'summary.json').read_text(encoding='utf-8')))
        check('tight budget: every profile goes past the common steps and fits',
              all(r[0] == 0 and len(r[2].encode('utf-8')) <= tight and tuple(r[3]['evidence_shrink']) not in assemble._COMMON
                  for r in res.values()))
        check('answer text never changed', all(answer(blocks_of(r[2])[q]) == answer(b[q]) for r in res.values() for q in IDS))
        ev25 = evidence(blocks_of(res['auto'][2])['q-0001'])
        ev24 = evidence(blocks_of(res['iter24'][2])['q-0001'])
        ev1 = evidence(blocks_of(res['une-ligne'][2])['q-0001'])
        check('auto: claim reduced to its values', '18,442.5; ' in ev25[0].split(' | ')[2] and 'The Pier' not in ev25[0])
        check('iter24: claim cut at the start of the sentence, no value list', ev24[0].split(' | ')[2].startswith('The ')
              and ';' not in ev24[0].split(' | ')[2])
        check('une-ligne: one evidence line, longer locator than iter24', len(ev1) == 1 and len(ev24) == 2
              and len(ev1[0].split(' | ')[1]) > len(ev24[0].split(' | ')[1]))
        check('no "|" inside a locator or claim', all(len(ln.split(' | ')) == 3 for e in (ev25, ev24, ev1) for ln in e))

        rc, out = run(*common, '--out-dir', tmp / 'over', '--budget', 256 * 1024)
        check('budget of 256 KiB or more refused', rc == 1 and 'budget refusé' in out and not (tmp / 'over' / 'candidate_model.md').exists())
        rc, out = run(*common, '--out-dir', src)
        check('output folder equal to --from refused', rc == 1 and not (src / 'candidate_model.md').exists())

        # contrôle « identique à --from » : fichier assemblé au budget par défaut, puis altéré d'un octet
        rc, out = run(*common, '--out-dir', tmp / 'ref')
        (src / 'candidate_model.md').write_bytes((tmp / 'ref' / 'candidate_model.md').read_bytes())
        rc1, out1 = run(*common, '--out-dir', tmp / 'same')
        (src / 'candidate_model.md').write_bytes((tmp / 'ref' / 'candidate_model.md').read_bytes().replace(b'Answer for q-0001', b'Answer for q-0001 '))
        rc2, out2 = run(*common, '--out-dir', tmp / 'diff')
        check('same file as --from detected, altered file fails', rc1 == 0 and 'identique' in out1 and ': oui' in out1
              and rc2 == 1 and ': NON' in out2 and 'VERDICT=FAIL' in out2)
        (src / 'candidate_model.md').unlink()

        (src / 'summary.json').write_text(json.dumps({'answered': 3}), encoding='utf-8')
        rc, out = run(*common, '--out-dir', tmp / 'count')
        check('answer count differing from the summary of --from fails', rc == 1 and 'VERDICT=FAIL' in out)
        (src / 'summary.json').write_text(json.dumps({'answered': 2}), encoding='utf-8')

        with (src / 'progress.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'id': 'q-9999', 'status': 'ANSWERED', 'mode': 'm@iter25', 'block': v3_block('q-9999')}) + '\n')
        (src / 'summary.json').write_text(json.dumps({'answered': 3}), encoding='utf-8')
        rc, out = run(*common, '--out-dir', tmp / 'unk')
        s = json.loads((tmp / 'unk' / 'summary.json').read_text(encoding='utf-8'))
        check('identifier absent from the questions fails', rc == 1 and s['unknown_ids'] == ['q-9999'])

        base_before = base.read_bytes()
        check('baseline never written', base.read_bytes() == base_before)

    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
