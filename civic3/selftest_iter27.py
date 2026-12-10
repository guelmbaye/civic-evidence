"""Contrôles de l'itération 27 : profils « deux-lignes » et « une-ligne-longue » de assemble.py, sur les fichiers SYNTHÉTIQUES
de selftest_iter26 (identifiants, emplacements et affirmations inventés).
  python civic3\\selftest_iter27.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assemble  # noqa: E402
import core  # noqa: E402
import selftest_iter26 as s26  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        data, base, src = s26.build(tmp)
        # une réponse de plus dont l'affirmation commence par un mot long : coupée à 4 caractères (« Time ... »), pas à 8
        blk = ('## q-0003\n\nAnswer for q-0003.\n\n### Evidence\n- SRC_cc30000000001 | Timetable.md, section "Spring changes", '
               'paragraph 3, second sentence | Timetables changed on 2031-03-14 for all Pier Nine sailings.\n')
        with (src / 'progress.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'id': 'q-0003', 'status': 'ANSWERED', 'mode': 'm@iter25', 'block': blk, 'block_facts': blk}) + '\n')
        (src / 'summary.json').write_text(json.dumps({'answered': 3}), encoding='utf-8')
        common = ['--data', data, '--baseline', base, '--from', src]
        rc, out = s26.run(*common, '--out-dir', tmp / 'big', '--budget', 200000)
        ref = s26.blocks_of((tmp / 'big' / 'candidate_model.md').read_text(encoding='utf-8'))

        head, base_blocks, _ = core.split_submission(base.read_text(encoding='utf-8'))
        chosen = {q: ref[q] for q in ('q-0001', 'q-0003', 'q-0004')}
        tight = len(assemble.assemble(s26.IDS, head, base_blocks, chosen, [assemble._COMMON[-1]], 0)[0].encode('utf-8')) - 1
        res = {}
        for prof in ('iter24', 'deux-lignes', 'une-ligne-longue'):
            rc, out = s26.run(*common, '--out-dir', tmp / prof, '--profile', prof, '--budget', tight)
            t = (tmp / prof / 'candidate_model.md').read_text(encoding='utf-8')
            res[prof] = (rc, s26.blocks_of(t), json.loads((tmp / prof / 'summary.json').read_text(encoding='utf-8')), t)
        check('both profiles PASS under the tight budget, past the common steps',
              all(res[p][0] == 0 and len(res[p][3].encode('utf-8')) <= tight and tuple(res[p][2]['evidence_shrink']) not in assemble._COMMON
                  for p in ('deux-lignes', 'une-ligne-longue')))
        check('answer text never changed', all(s26.answer(res[p][1][q]) == s26.answer(ref[q])
                                               for p in ('deux-lignes', 'une-ligne-longue') for q in s26.IDS))
        e24 = s26.evidence(res['iter24'][1]['q-0001'])
        e2 = s26.evidence(res['deux-lignes'][1]['q-0001'])
        e1 = s26.evidence(res['une-ligne-longue'][1]['q-0001'])
        claim = lambda ln: ln.split(' | ')[2]
        loc = lambda ln: ln.split(' | ')[1]
        check('deux-lignes: two lines kept, locator at least as long as iter24 at the same budget',
              len(e2) == 2 and len(e24) == 2 and len(loc(e2[0])) >= len(loc(e24[0])))
        f2 = s26.evidence(res['deux-lignes'][1]['q-0003'])
        f1 = s26.evidence(res['une-ligne-longue'][1]['q-0003'])
        check('deux-lignes and une-ligne-longue: claim cut at 4 characters, no value list',
              all(claim(ln) == 'The ...' for ln in (e2[0], e1[0])) and all(claim(ln) == 'Time ...' for ln in (f2[0], f1[0])))
        check('une-ligne-longue: one line, locator longer than with une-ligne', len(e1) == 1 and len(loc(e1[0])) > 40)
        check('no "|" inside a locator or claim', all(len(ln.split(' | ')) == 3 for e in (e2, e1) for ln in e))

        rc, out = s26.run(*common, '--out-dir', tmp / 'b262', '--profile', 'deux-lignes', '--budget', 262000)
        check('budget 262000 accepted', rc == 0 and 'VERDICT=PASS' in out)

        rc, out = s26.run(*common, '--out-dir', tmp / 'full', '--profile', 'une-ligne-longue', '--budget', 200000)
        full = s26.blocks_of((tmp / 'full' / 'candidate_model.md').read_text(encoding='utf-8'))
        check('generous budget: nothing shortened, even with une-ligne-longue', full == ref)

    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
