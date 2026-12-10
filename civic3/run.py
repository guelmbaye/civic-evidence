"""CIVIC-EVIDENCE V3 — exécutant.

Pour chaque question couverte par une famille : faits et conclusions calculés (le brouillon),
reformulation par le modèle (un appel, un second si un contrôle échoue), contrôles de fidélité,
bloc officiel. Les autres questions gardent le bloc de la baseline, recopié tel quel.

Deux fichiers candidats sont écrits : candidate_facts.md (brouillons calculés, sans le modèle)
et candidate_model.md (reformulation du modèle là où elle passe les contrôles, brouillon sinon).

  python civic3\\run.py --data .\\data --baseline .\\runs\\zindi-first-release\\submission.md --out-dir .\\v3-out
  python civic3\\run.py --data .\\data --out-dir .\\v3-out --no-model      (faits seuls, sans modèle)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_bikeshare  # noqa: E402
import fam_grid  # noqa: E402
import fam_load  # noqa: E402
import fam_trees  # noqa: E402
import fam_wfs  # noqa: E402
import fam_sncf  # noqa: E402
import fam_cityjson  # noqa: E402
import fam_gtfs  # noqa: E402
import fam_nullgeo  # noqa: E402
import fam_dsm  # noqa: E402
import fam_sanborn  # noqa: E402
import fam_stats19  # noqa: E402
import fam_helsinki  # noqa: E402
import fam_gtfsdir  # noqa: E402
import fam_zurich  # noqa: E402
import fam_montreal  # noqa: E402
import fam_papers  # noqa: E402
import fam_utility  # noqa: E402
import fam_ifc  # noqa: E402
import fam_rnb  # noqa: E402
import fam_worldcover  # noqa: E402
import fam_simstock  # noqa: E402
import fam_lidar  # noqa: E402
import fam_pvgis  # noqa: E402
import fam_certs  # noqa: E402
import fam_monthly  # noqa: E402
import fam_plan  # noqa: E402
import fam_excerpt  # noqa: E402
import fam_need  # noqa: E402
import fam_grdf  # noqa: E402

FAMILIES = [fam_bikeshare, fam_trees, fam_load, fam_grid, fam_wfs, fam_sncf, fam_cityjson, fam_gtfs, fam_stats19, fam_helsinki, fam_gtfsdir, fam_zurich, fam_montreal, fam_papers, fam_utility, fam_ifc, fam_rnb, fam_worldcover, fam_simstock, fam_lidar, fam_pvgis, fam_certs, fam_monthly, fam_plan, fam_excerpt, fam_need, fam_grdf, fam_dsm, fam_sanborn, fam_nullgeo]
MAX_CALLS, MAX_TOKENS = 15, 12000      # plafonds officiels par question
PER_CALL = 320
VERSION = 'iter25'


def family_of(q):
    for fam in FAMILIES:
        try:
            if all(s.path.is_file() for s in q.sources) and fam.applies(q):
                return fam
        except Exception:
            continue
    return None


def answer_question(q, fam, man, args, log):
    rec = {'id': q.qid, 'case': q.case, 'family': fam.NAME, 'question': q.text, 'calls': 0, 'tokens': 0}
    bad = [s.name for s in q.sources if not core.verify_source(s, man)]
    if bad:
        rec.update(status='SOURCE_MISMATCH', detail=bad)
        return rec, None
    facts, used = fam.facts_for(q)
    rec['skills'] = used
    rec['facts'] = [f.text for f in facts]
    if not any(f.kind not in ('doc', 'note') for f in facts):
        rec['status'] = 'NO_FACTS'
        return rec, None
    draft = core.draft_answer(facts)
    rec['draft'] = draft
    answer, origin = draft, 'draft'
    if not args.no_model:
        prompt = core.build_prompt(q, facts)
        attempts = []
        for attempt in range(2):
            extra = ''
            if attempts:
                chk = attempts[-1]['check']
                extra = ('\n\nYour previous rewrite was rejected. '
                         + (f'It used numbers that are not in the DRAFT: {", ".join(chk["foreign"])}. ' if chk['foreign'] else '')
                         + (f'It left out these numbers: {", ".join(chk["missing"])}. ' if chk['missing'] else '')
                         + ('It changed a [KEEP] line. ' if chk['lost_keep'] else '')
                         + ('It added content that is not in the DRAFT. ' if chk['novelty'] > core.MAX_NOVELTY or chk['added'] or not chk['polarity'] else '')
                         + ('Its length was too far from the DRAFT. ' if not chk['size'] else '')
                         + ('It repeated a sentence. ' if chk.get('repeated') else '')
                         + ('It did not start with the first sentence of the DRAFT. ' if not chk.get('lead', True) else '')
                         + 'Stay closer to the DRAFT.')
            t0 = time.time()
            out = core.ollama_chat(args.host, args.model, core.SYSTEM, prompt + extra, num_predict=PER_CALL, timeout=args.timeout)
            rec['calls'] += 1
            rec['tokens'] += out['eval_count']
            text = core.tidy(out['text'])
            chk = core.check_answer(text, q, facts)
            attempts.append({'text': text, 'check': chk, 'seconds': round(time.time() - t0, 1), 'eval_count': out['eval_count'],
                             'done_reason': out['done_reason']})
            if chk['ok'] and out['done_reason'] != 'length':
                answer, origin = text, 'model'
                break
        rec['attempts'] = attempts
    assert rec['calls'] <= MAX_CALLS and rec['tokens'] <= MAX_TOKENS
    rec.update(status='ANSWERED', origin=origin, answer=answer)
    rec['block_facts'] = core.render_block(q.qid, draft, facts)
    return rec, core.render_block(q.qid, answer, facts)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--data', type=Path, required=True)
    p.add_argument('--baseline', type=Path, help='soumission de repli, lue seule')
    p.add_argument('--out-dir', type=Path, required=True)
    p.add_argument('--model', default='qwen3:1.7b')
    p.add_argument('--host', default='http://127.0.0.1:11434')
    p.add_argument('--timeout', type=int, default=900)
    p.add_argument('--no-model', action='store_true', help='ne pas appeler le modèle : la réponse est la liste des faits')
    p.add_argument('--limit', type=int, default=0, help='ne traiter que les N premières questions couvertes')
    p.add_argument('--questions', default='Test.csv')
    p.add_argument('--reuse', type=Path, help='dossier de sortie précédent : réutilise la réponse du modèle quand le bloc de faits est identique')
    a = p.parse_args(argv)
    a.out_dir.mkdir(parents=True, exist_ok=True)

    questions, man = core.load_questions(a.data, a.questions)
    base_sha = None
    head, blocks, order = '# Submission\n\n', {}, [q.qid for q in questions]
    if a.baseline:
        raw = a.baseline.read_bytes()
        base_sha = hashlib.sha256(raw).hexdigest()
        head, blocks, _ = core.split_submission(raw.decode('utf-8-sig'))

    progress = a.out_dir / 'progress.jsonl'
    done = {}
    if progress.exists():
        for line in progress.read_text(encoding='utf-8').splitlines():
            r = json.loads(line)
            if r.get('mode') == ('no-model' if a.no_model else a.model) + '@' + VERSION:
                done[r['id']] = r
    reuse = {}
    if a.reuse and (a.reuse / 'progress.jsonl').exists():
        for line in (a.reuse / 'progress.jsonl').read_text(encoding='utf-8').splitlines():
            r = json.loads(line)
            if r.get('status') == 'ANSWERED' and r.get('block') and str(r.get('mode', '')).split('@')[0] == ('no-model' if a.no_model else a.model):
                reuse[r['id']] = r
    covered = [(q, family_of(q)) for q in questions]
    covered = [(q, f) for q, f in covered if f]
    if a.limit:
        covered = covered[:a.limit]
    print(f'questions : {len(questions)} ; couvertes par une famille : {len(covered)} ; déjà faites : {sum(1 for q, _ in covered if q.qid in done)}')

    new_blocks, fact_blocks, recs = {}, {}, []
    for i, (q, fam) in enumerate(covered, 1):
        if q.qid in done:
            rec = done[q.qid]
            block = rec.get('block')
        elif q.qid in reuse and reuse[q.qid].get('block_facts') == core.render_block(q.qid, core.draft_answer(fam.facts_for(q)[0]), fam.facts_for(q)[0]):
            rec = dict(reuse[q.qid], mode=('no-model' if a.no_model else a.model) + '@' + VERSION, reused=str(a.reuse))
            block = rec['block']
            with progress.open('a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        else:
            try:
                rec, block = answer_question(q, fam, man, a, None)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                print(f'ARRÊT : modèle injoignable ou délai dépassé ({exc}). Vérifier `ollama ps`, puis relancer la même commande : '
                      f'les questions déjà faites ne sont pas rejouées.')
                return 2
            rec['mode'] = ('no-model' if a.no_model else a.model) + '@' + VERSION
            rec['block'] = block
            with progress.open('a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        recs.append(rec)
        if block:
            new_blocks[q.qid] = block
            fact_blocks[q.qid] = rec.get('block_facts') or block
        print(f'[{i}/{len(covered)}] {q.qid[:8]} {rec["status"]} {rec.get("origin", "")} appels={rec["calls"]} tokens={rec["tokens"]}')

    shrink_used = [None]

    def assemble(chosen, cap=None):
        out = []
        for qid in order:
            b = chosen.get(qid) or blocks.get(qid)
            if b is None:
                b = f'## {qid}\n\nInsufficient evidence in the supplied sources.\n\n### Evidence\n- none | none | none\n'
            elif cap and (qid in chosen or (len(cap) > 4 and cap[4])):
                # cinquième élément du palier : les preuves des blocs restés à la baseline sont aussi raccourcies
                b = core.shorten_evidence(b, *cap[:4], dedupe=len(cap) > 5 and cap[5], per_source=len(cap) > 6 and cap[6],
                                          numeric=cap[7] if len(cap) > 7 else 0)
            out.append(b.rstrip('\n') + '\n')
        text_ = (head.rstrip('\n') + '\n\n' if head.strip() else '# Submission\n\n') + '\n'.join(out)
        if cap is None and len(text_.encode('utf-8')) > core.SIZE_BUDGET:
            # au-delà du budget, on raccourcit l'affirmation des lignes de preuve V3 (source et emplacement intacts)
            for c_ in core.SHRINK_STEPS:
                out, text_ = assemble(chosen, c_)
                if len(text_.encode('utf-8')) <= core.SIZE_BUDGET:
                    shrink_used[0] = c_
                    break
        return out, text_

    out_blocks, text_facts = assemble(fact_blocks)
    (a.out_dir / 'candidate_facts.md').write_text(text_facts, encoding='utf-8', newline='\n')
    text = text_facts
    if not a.no_model:
        out_blocks, text = assemble(new_blocks)
        (a.out_dir / 'candidate_model.md').write_text(text, encoding='utf-8', newline='\n')

    review = ['# Relecture des réponses V3', '']
    for r in recs:
        review += [f'## {r["id"][:8]} — {r["status"]} {r.get("origin", "")} ({", ".join(r.get("skills", []))})', '',
                   f'**Q.** {r["question"]}', '', f'**Brouillon calculé.** {r.get("draft", "—")}', '']
        for n, x in enumerate(r.get('attempts', []), 1):
            c = x['check']
            why = [k for k, bad in (('nombre étranger ' + ','.join(c['foreign']), c['foreign']), ('nombre manquant ' + ','.join(c['missing']), c['missing']),
                                    ('conclusion modifiée', c['lost_keep']), ('oui/non ajouté ou négation perdue', not c['polarity']),
                                    (f'ajouts {c["novelty"]}', c['novelty'] > core.MAX_NOVELTY), ('phrase ajoutée', c.get('added')), ('longueur hors bornes', not c['size']),
                                    ('phrase répétée', c.get('repeated')), ('première phrase déplacée', not c.get('lead', True)),
                                    ('forme', not c['clean']), ('réponse coupée à la longueur maximale', x.get('done_reason') == 'length')) if bad]
            ok_ = c['ok'] and x.get('done_reason') != 'length'
            review += [f'**Modèle, essai {n} — {"accepté" if ok_ else "rejeté : " + " ; ".join(why)}** (ajouts {c["novelty"]}). {x["text"]}', '']
    (a.out_dir / 'review.md').write_text('\n'.join(review), encoding='utf-8', newline='\n')

    summary = {'questions': len(questions), 'covered': len(covered),
               'answered': sum(1 for r in recs if r['status'] == 'ANSWERED'),
               'by_model': sum(1 for r in recs if r.get('origin') == 'model'),
               'reused': sum(1 for r in recs if r.get('reused')),
               'by_draft': sum(1 for r in recs if r.get('origin') == 'draft'),
               'no_facts': sum(1 for r in recs if r['status'] == 'NO_FACTS'),
               'source_mismatch': sum(1 for r in recs if r['status'] == 'SOURCE_MISMATCH'),
               'max_calls': max([r['calls'] for r in recs] or [0]), 'max_tokens': max([r['tokens'] for r in recs] or [0]),
               'blocks_total': len(out_blocks), 'ids_unique': len(set(order)) == len(order),
               'bytes': len(text.encode('utf-8')), 'under_256k': max(len(text.encode('utf-8')), len(text_facts.encode('utf-8'))) < 256 * 1024,
               'evidence_shrink': list(shrink_used[0]) if shrink_used[0] else None,
               'baseline_sha256': base_sha, 'model': None if a.no_model else a.model,
               'outputs': [str(a.out_dir / 'candidate_facts.md')] + ([] if a.no_model else [str(a.out_dir / 'candidate_model.md')])}
    if a.baseline:
        summary['baseline_unchanged'] = hashlib.sha256(a.baseline.read_bytes()).hexdigest() == base_sha
    (a.out_dir / 'summary.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    ok = (summary['source_mismatch'] == 0 and summary['ids_unique'] and summary['under_256k']
          and summary['blocks_total'] == len(questions) and summary.get('baseline_unchanged', True))
    print(f"réponses V3 : {summary['answered']}/{summary['covered']} (modèle {summary['by_model']}, repli sur les faits {summary['by_draft']}, sans fait {summary['no_facts']})")
    if summary['reused']:
        print(f"dont reprises à l'identique de {a.reuse} : {summary['reused']}")
    print('VERDICT=' + ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
