"""Réassemble les fichiers de soumission à partir d'un dossier de sortie déjà produit par run.py (progress.jsonl), sans recalculer
les faits ni appeler le modèle : seules la mise en forme des lignes de preuve et le budget de taille changent.

  python civic3\\assemble.py --data .\\data --baseline .\\runs\\zindi-first-release\\submission.md --from .\\v3-out-25 --profile iter24 --budget 262000 --out-dir .\\v3-out-25-fmt24

Profils (barème de raccourcissement des preuves appliqué jusqu'à tenir dans le budget) :
  auto       barème de run.py (itération 25 : affirmations réduites à leurs valeurs, deux lignes par réponse) ;
  iter24     barème de l'itération 24 (affirmation coupée au début de la phrase, deux lignes par réponse) ;
  une-ligne  une ligne par réponse, emplacement long, affirmation réduite à ses valeurs ;
  deux-lignes        (itération 27) deux lignes par réponse, emplacement le plus long possible, affirmation réduite à son premier mot ;
  une-ligne-longue   (itération 27) une ligne par réponse, emplacement presque entier, affirmation réduite à son premier mot.
Avec --profile auto et le budget par défaut, la sortie doit être identique octet pour octet au candidate_model.md du dossier --from
(contrôle affiché). Le texte des réponses n'est jamais modifié.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

T = True
# tronc commun : jusqu'au retrait des doublons (identique dans les barèmes des itérations 18 à 25)
_COMMON = core.SHRINK_STEPS[:core.SHRINK_STEPS.index((20, 30, 3, T, T, T)) + 1]
PROFILES = {
    'auto': list(core.SHRINK_STEPS),
    # barème de l'itération 24 (core.py de CIVIC-EVIDENCE-V3-iter24.zip), recopié tel quel
    'iter24': _COMMON + [(15, 30, 3, T, T, T), (12, 30, 3, T, T, T), (12, 25, 3, T, T, T), (12, 20, 3, T, T, T), (12, 20, 2, T, T, T),
                         (12, 20, 2, T, T, T, T), (8, 20, 2, T, T, T, T), (8, 18, 2, T, T, T, T), (8, 15, 2, T, T, T, T),
                         (4, 15, 2, T, T, T, T), (4, 12, 2, T, T, T, T), (12, 20, 1, T, T, T)],
    # une seule ligne par réponse (la première source), l'emplacement d'abord, puis les valeurs de l'affirmation
    'une-ligne': _COMMON + [(10, 60, 1, T, T, T, T, 40), (10, 56, 1, T, T, T, T, 36), (8, 52, 1, T, T, T, T, 32),
                            (8, 48, 1, T, T, T, T, 32), (8, 44, 1, T, T, T, T, 28), (8, 40, 1, T, T, T, T, 28),
                            (6, 40, 1, T, T, T, T, 24), (6, 36, 1, T, T, T, T, 24), (6, 32, 1, T, T, T, T, 20),
                            (6, 30, 1, T, T, T, T, 16), (12, 20, 1, T, T, T)],
    # itération 27 : l'emplacement d'abord, affirmation réduite à son premier mot (pas de liste de valeurs)
    'deux-lignes': _COMMON + [(4, 30, 2, T, T, T, T), (4, 28, 2, T, T, T, T), (4, 26, 2, T, T, T, T), (4, 24, 2, T, T, T, T),
                              (4, 22, 2, T, T, T, T), (4, 20, 2, T, T, T, T), (4, 18, 2, T, T, T, T), (4, 15, 2, T, T, T, T),
                              (4, 12, 2, T, T, T, T), (12, 20, 1, T, T, T)],
    'une-ligne-longue': _COMMON + [(4, 96, 1, T, T, T, T), (4, 88, 1, T, T, T, T), (4, 80, 1, T, T, T, T), (4, 72, 1, T, T, T, T),
                                   (4, 64, 1, T, T, T, T), (4, 56, 1, T, T, T, T), (4, 48, 1, T, T, T, T), (4, 40, 1, T, T, T, T),
                                   (12, 20, 1, T, T, T)],
}
LIMIT = 256 * 1024  # conseil d'un participant : rester sous 256 Kio


def read_blocks(from_dir: Path):
    """{id: (bloc du modèle, bloc des faits)} pour le dernier passage de run.py consigné dans progress.jsonl (même mode
    « modèle@version » que la dernière ligne, comme run.py qui ne reprend que les enregistrements de sa version)."""
    rows = [json.loads(line) for line in (from_dir / 'progress.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    mode = rows[-1].get('mode') if rows else None
    out = {}
    for r in rows:
        if r.get('mode') != mode:
            continue
        if r.get('status') == 'ANSWERED' and r.get('block'):
            out[r['id']] = (r['block'], r.get('block_facts') or r['block'])
        else:
            out.pop(r.get('id'), None)
    return out, mode


def assemble(order, head, blocks, chosen, ladder, budget):
    """Même assemblage que run.py : (texte, palier retenu ou None)."""
    def build(cap):
        out = []
        for qid in order:
            b = chosen.get(qid) or blocks.get(qid)
            if b is None:
                b = f'## {qid}\n\nInsufficient evidence in the supplied sources.\n\n### Evidence\n- none | none | none\n'
            elif cap and (qid in chosen or (len(cap) > 4 and cap[4])):
                b = core.shorten_evidence(b, *cap[:4], dedupe=len(cap) > 5 and cap[5], per_source=len(cap) > 6 and cap[6],
                                          numeric=cap[7] if len(cap) > 7 else 0)
            out.append(b.rstrip('\n') + '\n')
        return (head.rstrip('\n') + '\n\n' if head.strip() else '# Submission\n\n') + '\n'.join(out)

    text = build(None)
    if len(text.encode('utf-8')) <= budget:
        return text, None
    for cap in ladder:
        text = build(cap)
        if len(text.encode('utf-8')) <= budget:
            return text, cap
    return text, ladder[-1]


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--data', type=Path, required=True)
    p.add_argument('--baseline', type=Path, required=True, help='soumission de repli, lue seule')
    p.add_argument('--from', dest='src', type=Path, required=True, help='dossier de sortie de run.py (progress.jsonl)')
    p.add_argument('--out-dir', type=Path, required=True)
    p.add_argument('--profile', choices=sorted(PROFILES), default='auto')
    p.add_argument('--budget', type=int, default=core.SIZE_BUDGET, help=f'octets, au plus {LIMIT - 1}')
    p.add_argument('--questions', default='Test.csv')
    a = p.parse_args(argv)
    if a.budget >= LIMIT:
        print(f'budget refusé : {a.budget} octets, il doit rester sous 256 Kio ({LIMIT} octets)')
        return 1
    if a.out_dir.resolve() == a.src.resolve():
        print('le dossier de sortie doit être différent du dossier --from')
        return 1
    a.out_dir.mkdir(parents=True, exist_ok=True)

    questions, _ = core.load_questions(a.data, a.questions)
    order = [q.qid for q in questions]
    raw = a.baseline.read_bytes()
    base_sha = hashlib.sha256(raw).hexdigest()
    head, blocks, _ = core.split_submission(raw.decode('utf-8-sig'))
    got, mode = read_blocks(a.src)
    unknown = sorted(set(got) - set(order))
    model = {k: v[0] for k, v in got.items() if k in set(order)}
    facts = {k: v[1] for k, v in got.items() if k in set(order)}

    ladder = PROFILES[a.profile]
    text_m, cap_m = assemble(order, head, blocks, model, ladder, a.budget)
    text_f, cap_f = assemble(order, head, blocks, facts, ladder, a.budget)
    (a.out_dir / 'candidate_model.md').write_text(text_m, encoding='utf-8', newline='\n')
    (a.out_dir / 'candidate_facts.md').write_text(text_f, encoding='utf-8', newline='\n')

    same = None
    prev = a.src / 'candidate_model.md'
    if a.profile == 'auto' and a.budget == core.SIZE_BUDGET and prev.exists():
        same = prev.read_bytes() == text_m.encode('utf-8')
    ids = [ln[3:].strip() for ln in text_m.splitlines() if ln.startswith('## ')]
    prev_summary = a.src / 'summary.json'
    answered_before = json.loads(prev_summary.read_text(encoding='utf-8')).get('answered') if prev_summary.exists() else None
    summary = {'from': str(a.src), 'mode_in_from': mode, 'profile': a.profile, 'budget': a.budget, 'answered': len(model), 'answered_in_from': answered_before,
               'unknown_ids': unknown, 'blocks_total': len(ids), 'ids_in_order': ids == order, 'ids_unique': len(set(ids)) == len(ids),
               'bytes': len(text_m.encode('utf-8')), 'bytes_facts': len(text_f.encode('utf-8')),
               'under_256k': max(len(text_m.encode('utf-8')), len(text_f.encode('utf-8'))) < LIMIT,
               'evidence_shrink': list(cap_m) if cap_m else None, 'evidence_shrink_facts': list(cap_f) if cap_f else None,
               'sha256': hashlib.sha256(text_m.encode('utf-8')).hexdigest(), 'baseline_sha256': base_sha,
               'baseline_unchanged': hashlib.sha256(a.baseline.read_bytes()).hexdigest() == base_sha,
               'same_as_from': same,
               'outputs': [str(a.out_dir / 'candidate_facts.md'), str(a.out_dir / 'candidate_model.md')]}
    (a.out_dir / 'summary.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    ok = (summary['ids_in_order'] and summary['ids_unique'] and summary['blocks_total'] == len(order) and summary['under_256k']
          and summary['baseline_unchanged'] and not unknown and (answered_before is None or answered_before == len(model))
          and same is not False)
    print(f"profil {a.profile} : {summary['bytes']} octets, palier {summary['evidence_shrink']}, réponses V3 {len(model)}")
    if same is not None:
        print(f"identique à {prev} : {'oui' if same else 'NON'}")
    print('VERDICT=' + ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
