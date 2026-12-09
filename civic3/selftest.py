"""Contrôles sans modèle sur un jeu SYNTHÉTIQUE écrit ici (aucune donnée ni question du concours).

Vérifie que les outils de la famille restent justes sur d'autres enregistrements que ceux
du concours, et que le contrôle nombre par nombre et le rendu officiel tiennent.
  python civic3\\selftest.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import fam_bikeshare as fam  # noqa: E402
import run  # noqa: E402

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name)


def build(tmp: Path):
    """Trois dates de mars 2019 ; le 2 mars n'a pas l'heure 7 ; le 3 mars est férié et n'a que les heures 10 à 12."""
    data = tmp / 'data'
    (data / 'sources').mkdir(parents=True)
    hcols = 'instant,dteday,season,yr,mnth,hr,holiday,weekday,workingday,weathersit,temp,atemp,hum,windspeed,casual,registered,cnt'.split(',')
    hours, days, inst = [], [], 0
    plan = {'2019-03-01': (range(24), 0, 5, 1), '2019-03-02': ([h for h in range(24) if h != 7], 0, 6, 0), '2019-03-03': ([10, 11, 12], 1, 0, 0)}
    for n, (iso, (hrs, hol, wk, wd)) in enumerate(plan.items(), 1):
        cas = reg = 0
        temps = []
        for h in hrs:
            inst += 1
            c_, r_ = h % 3 + n, 2 * h + 10 * n
            cas += c_
            reg += r_
            t = round(0.2 + h / 100, 2)
            temps.append(t)
            hours.append([inst, iso, 1, 0, 3, h, hol, wk, wd, 3 if (iso, h) == ('2019-03-03', 11) else 1, t, 0.3, 0.5, 0.2, c_, r_, c_ + r_])
        days.append([n, iso, 1, 0, 3, hol, wk, wd, 1, round(sum(temps) / len(temps), 6), 0.3, 0.5, 0.2, cas, reg, cas + reg])
    files = {
        'SRC_h__trips_hourly.csv': [hcols] + hours,
        'SRC_d__trips_daily.csv': [[c for c in hcols if c != 'hr']] + days,
    }
    for name, rows in files.items():
        with (data / 'sources' / name).open('w', encoding='utf-8', newline='') as f:
            csv.writer(f).writerows(rows)
    (data / 'sources' / 'SRC_g__Notes.txt').write_text(
        'Files\n- trips_hourly.csv : hourly counts. Records: 51 hours\n- temp : Normalized temperature. The values are divided to 50 (max)\n'
        '- workingday : 1 when the day is neither weekend nor holiday, otherwise 0.\n', encoding='utf-8')
    man = [['Source_ID', 'File', 'Source_Set', 'Original_File', 'SHA256', 'Bytes']]
    for sid, name, orig in (('SRC_h', 'SRC_h__trips_hourly.csv', 'trips_hourly.csv'), ('SRC_d', 'SRC_d__trips_daily.csv', 'trips_daily.csv'),
                            ('SRC_g', 'SRC_g__Notes.txt', 'Notes.txt')):
        raw = (data / 'sources' / name).read_bytes()
        man.append([sid, 'sources/' + name, 'Test', orig, hashlib.sha256(raw).hexdigest(), len(raw)])
    with (data / 'SourceManifest.csv').open('w', encoding='utf-8', newline='') as f:
        csv.writer(f).writerows(man)
    qs = [('q-cover', 'How many hourly rows are there for 2 March 2019, and which hour label is absent?'),
          ('q-total', 'Reconcile the daily cnt totals with the hourly file: total rentals in each, and on how many dates do they disagree?'),
          ('q-flag', 'Is 3 March 2019 a working day according to the supplied flags?'),
          ('q-flag2', 'Is 1 March 2019 a working day according to the supplied flags?'),
          ('q-join', 'Can I join the two tables on instant? What is instant 2 in each file?'),
          ('q-budget', 'Hypothetical: 2 credits per casual rental and 0.5 per registered rental, plus 10 credits for each of those dates with at least one rental, for 1-2 March 2019. What is the total?'),
          ('q-temp', 'For the first hourly row, what temperature does the documented temp convention give?'),
          ('q-none', 'What is the capital of France?')]
    with (data / 'Test.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Case_ID', 'Domain', 'Question', 'Context', 'Source_IDs'])
        for qid, text in qs:
            w.writerow([qid, 'case-x', 'transport', text, 'Synthetic. Round derived figures to two decimals.', json.dumps(['SRC_d', 'SRC_h', 'SRC_g'])])
    return data, hours, days


class Mock(BaseHTTPRequestHandler):
    replies = []
    seen = []

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        Mock.seen.append(req)
        text = Mock.replies.pop(0) if Mock.replies else ''
        if text == '<ECHO>':
            user = req['messages'][1]['content']
            text = ' '.join(l.replace('[KEEP] ', '') for l in user.split('DRAFT:')[1].split('Write the rewritten')[0].splitlines() if l.strip())
        body = json.dumps({'message': {'role': 'assistant', 'content': text}, 'done': True, 'done_reason': 'stop',
                           'eval_count': 40, 'prompt_eval_count': 300}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        data, hours, days = build(tmp)
        qs, man = core.load_questions(data)
        byid = {q.qid: q for q in qs}
        facts = {qid: fam.facts_for(q)[0] for qid, q in byid.items()}
        text = {qid: ' '.join(f.text for f in fs) for qid, fs in facts.items()}

        check('family_detected_by_schema_not_by_file_name', fam.applies(byid['q-cover']))
        check('coverage_counts_rows_and_names_absent_hour', '23 hourly rows' in text['q-cover'] and 'Hour label 7 is the only one absent' in text['q-cover'])
        tot = sum(r[-1] for r in hours)
        check('reconcile_totals_recomputed_independently', f'{tot} in trips_daily.csv and {tot} in trips_hourly.csv' in text['q-total']
              and 'gives 0 dates out of 3' in text['q-total'])
        check('flags_read_from_the_cited_date', 'holiday=1' in text['q-flag'] and 'workingday=0' in text['q-flag'])
        check('conclusion_follows_the_data_both_ways', 'is not flagged as a working day' in text['q-flag']
              and '1 March 2019 is flagged as a working day' in text['q-flag2'] and 'a Friday' in text['q-flag2'])
        check('join_conclusion_computed', 'instant is not a valid key' in text['q-join'] and 'only 1 refers to the same date' in text['q-join'])
        cas = days[0][-3] + days[1][-3]
        reg = days[0][-2] + days[1][-2]
        check('budget_uses_question_rates', core.group_thousands(core.rnd(2 * cas + 0.5 * reg + 20)) + ' credits' in text['q-budget'])
        check('thousands_grouped_but_not_years_or_ids', core.group_thousands('In 2012 the total was 1243103 (mean 4584.82); instant 17379, yr=2011, "17389 rows".') == 'In 2012 the total was 1,243,103 (mean 4,584.82); instant 17379, yr=2011, "17389 rows".')
        check('keep_mark_removed_not_punished', core.tidy('[KEEP] The date is present.') == 'The date is present.')
        check('convention_read_from_the_supplied_document', 'divided by 50' in text['q-temp'] and 'into 10.00' in text['q-temp'])
        check('unrelated_question_gets_no_fact', facts['q-none'] == [])
        check('every_data_fact_names_a_source_and_locator', all(f.sid and f.locator for fs in facts.values() for f in fs))

        f0 = facts['q-cover']
        d0 = core.draft_answer(f0)
        good = core.check_answer(d0, byid['q-cover'], f0)
        bad = core.check_answer('There are 22 hourly rows and hour label 7 is absent.', byid['q-cover'], f0)
        miss = core.check_answer('Hour label 7 is absent.', byid['q-cover'], f0)
        fj = facts['q-join']
        dj = core.draft_answer(fj)
        check('draft_passes_its_own_checks', core.check_answer(dj, byid['q-join'], fj)['ok'])
        check('added_yes_rejected', not core.check_answer('Yes. ' + dj, byid['q-join'], fj)['ok'])
        check('altered_conclusion_rejected', not core.check_answer(dj.replace('is not a valid key', 'is a valid key'), byid['q-join'], fj)['ok'])
        check('invented_reason_rejected', not core.check_answer(dj + ' This probably happened because the publisher excluded several corrupted header entries during export.', byid['q-join'], fj)['ok'])
        check('number_check_accepts_exact_copy', good['ok'])
        s0 = core.sentences(dj)
        check('repeated_sentence_rejected', not core.check_answer(dj + ' ' + s0[-1], byid['q-join'], fj)['ok'])
        check('moved_first_sentence_rejected', len(s0) < 2 or not core.check_answer(' '.join(s0[1:] + s0[:1]), byid['q-join'], fj)['ok'])
        check('truncated_answer_rejected', not core.check_answer(dj[:len(dj) // 3], byid['q-join'], fj)['ok'])
        check('number_check_rejects_foreign_number', not bad['ok'] and bad['foreign'] == ['22'])
        check('number_check_rejects_missing_required_number', not miss['ok'] and miss['missing'] == ['23'])
        check('numbers_normalised', core.numbers_in('1,243,103 rentals, 64.880% and 0.50') == ['1243103', '64.88', '0.5'])
        check('date_range_parsed', core.parse_dates('for 29–30 October 2012 and Christmas Day 2012') == ['2012-10-29', '2012-10-30', '2012-12-25'])
        check('rounding_half_up', core.rnd(2.675) == '2.68' and core.rnd(0.3634782608, 6) == '0.363478')

        base = tmp / 'baseline.md'
        base.write_text('# Submission\n\n' + '\n'.join(f'## {q.qid}\n\nBASE {q.qid}\n\n### Evidence\n- SRC_d | x | y\n' for q in qs), encoding='utf-8')
        sha = hashlib.sha256(base.read_bytes()).hexdigest()
        srv = HTTPServer(('127.0.0.1', 0), Mock)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        host = f'http://127.0.0.1:{srv.server_port}'
        # q-cover : 1er essai avec un nombre étranger puis bonne réponse ; les autres : écho des faits ; q-temp : deux rejets -> repli
        Mock.replies = ['There are 99 rows.', '<ECHO>', '<ECHO>', '<ECHO>', '<ECHO>', '<ECHO>', '<ECHO>', 'About 12 degrees.', 'Roughly 11.']
        code = run.main(['--data', str(data), '--baseline', str(base), '--out-dir', str(tmp / 'out'), '--host', host, '--model', 'mock'])
        srv.shutdown()
        out = (tmp / 'out' / 'candidate_model.md').read_text(encoding='utf-8')
        facts_only = (tmp / 'out' / 'candidate_facts.md').read_text(encoding='utf-8')
        summ = json.loads((tmp / 'out' / 'summary.json').read_text(encoding='utf-8'))
        head, blocks, order = core.split_submission(out)
        check('runner_passes', code == 0 and summ['answered'] == 7 and summ['covered'] == 8 and summ['no_facts'] == 1)
        check('retry_after_rejected_answer', summ['by_model'] == 6 and summ['by_draft'] == 1 and summ['max_calls'] == 2)
        check('facts_only_file_has_same_ids', core.split_submission(facts_only)[2] == [q.qid for q in qs])
        check('uncovered_question_keeps_baseline_block_verbatim', blocks['q-none'].strip() == f'## q-none\n\nBASE q-none\n\n### Evidence\n- SRC_d | x | y')
        check('every_id_once_in_official_order', order == [q.qid for q in qs])
        check('evidence_lines_have_three_fields', all(l.count(' | ') == 2 for b in blocks.values() for l in b.splitlines() if l.startswith('- ')))
        check('baseline_file_untouched', hashlib.sha256(base.read_bytes()).hexdigest() == sha)
        check('requests_deterministic_no_thinking', all(r['options']['temperature'] == 0 and r['think'] is False and r['stream'] is False for r in Mock.seen))
        check('budget_within_official_limits', summ['max_calls'] <= 15 and summ['max_tokens'] <= 12000)
    ok = sum(1 for _, c in RESULTS if c)
    print(f'{"PASS" if ok == len(RESULTS) else "FAIL"} {ok}/{len(RESULTS)}')
    return 0 if ok == len(RESULTS) else 1


if __name__ == '__main__':
    sys.exit(main())
