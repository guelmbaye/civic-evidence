"""One-time, fail-closed migration of the specified legacy Ollama timeout.

Does NOT inspect Test answers or sources. Never retries the interrupted model call.
The new checkpoint is a distinct file; the original stays unchanged.
"""
import argparse
import copy
import json
import os
from collections import Counter
from pathlib import Path

from gate0 import rows, sha
from competition_engine import questions
from competition_runner import (
    MODULES, ROOT, evidence_rows, fingerprint, template_ids,
    validate_budget, verify_model,
)

# The released legacy source bytes from the original four distribution archives.
# No migration permitted for an unexpected/modified legacy runtime.
LEGACY = {
    'competition_runner.py': '594349bcaec77c6e39874518ded81e8e06cbf4bba640bce2d2b418a20d49c62f',
    'extended_evidence.py': '0b3463924ef8bad12d16445efb5ca6deeaf364696241cedf942563ab7b6b3b68',
    'hybrid_solver.py': '4e42fd0c83e380add4bf61fde10b5835352e8f7a86f0d39252c576c9a6f2777a',
    'gate3_evidence_worker.py': '9b318cbfc1ba84cc2d0478cdb91dfc30f151c7c22edaf810775a5abfbf5564d8',
}


def check_legacy_code(old, new):
    old_code = old.get('code')
    if not isinstance(old_code, dict) or set(old_code) != set(MODULES):
        raise ValueError('Unknown legacy module inventory')
    if set(new.get('code', {})) != set(MODULES):
        raise ValueError('New module inventory unexpectedly changed')
    for name in MODULES:
        required = LEGACY.get(name, new['code'][name])
        if old_code[name] != required:
            raise ValueError(f'Legacy code hash does not match release: {name}')
    # All non-code inputs, model, runtime and options must be unchanged.
    if {k: v for k, v in old.items() if k != 'code'} != {
        k: v for k, v in new.items() if k != 'code'
    }:
        raise ValueError('Split/data/model/dependencies/options changed; migration forbidden')


def migrate(data, original, destination, timeout):
    original = Path(original).resolve()
    destination = Path(destination).resolve()
    data = Path(data).resolve()
    if original == destination or destination.exists():
        raise FileExistsError('New checkpoint must use a nonexistent, different path')
    if not original.is_file() or original.with_name(original.name + '.lock').exists():
        raise ValueError('Legacy checkpoint missing or locked; ensure old runner is stopped')
    old_bytes = original.read_bytes()
    state = json.loads(old_bytes)
    if state.get('status') != 'HALTED' or not isinstance(state.get('records'), dict):
        raise ValueError('Not a HALTED legacy checkpoint')
    fp_old = state['fingerprint']
    if fp_old.get('split') != 'Test' or fp_old.get('live') is not True:
        raise ValueError('Expected original live Test run')
    if fp_old.get('timeout') != timeout:
        raise ValueError('Timeout must match original checkpoint')
    qs = questions(data, 'Test')
    ids = template_ids(data, qs, 'Test')
    if state.get('ids') != ids:
        raise ValueError('Question IDs/order changed')
    new_fp = fingerprint(data, 'Test', True, verify_model(), timeout)
    check_legacy_code(fp_old, new_fp)

    recorded = state['records']
    key = state.get('inflight')
    if key not in ids or key in recorded:
        raise ValueError('No unique unresolved inflight ID')
    if list(recorded) != ids[:len(recorded)] or key != ids[len(recorded)]:
        raise ValueError('Recorded/inflight order differs from a single interrupted run')
    r = copy.deepcopy(state.get('last_worker_result'))
    if not isinstance(r, dict) or not (
        r.get('id') == key and r.get('split') == 'Test'
        and r.get('route') == 'extended_grounded'
        and r.get('status') == 'UNRESOLVED'
        and r.get('model_calls') == 1
        and r.get('generated_tokens') is None
        and r.get('raw_response') is None
        and r.get('answer') is None
        and r.get('error') == 'TimeoutError: timed out'
    ):
        raise ValueError('Interrupted worker does not match known legacy HTTP timeout')
    if state.get('last_error') != 'ValueError: Missing or invalid token telemetry':
        raise ValueError('Unexpected legacy halt reason')

    manifest = {}
    for item in rows(data / 'SourceManifest.csv'):
        if item['Source_ID'] in manifest:
            raise ValueError('Duplicate source ID in manifest')
        manifest[item['Source_ID']] = item
    indexed = {q['ID']: q for q in qs}
    # Revalidate the ten retained responses without re-executing their models.
    for qid, previous in recorded.items():
        if previous.get('id') != qid or previous.get('split') != 'Test':
            raise ValueError('Mismatching recorded result')
        validate_budget(previous, True)
        evidence_rows(indexed[qid], previous, manifest)

    # A single request with num_predict=96 was issued by the EXACT legacy code.
    # This is an upper bound, not an observed usage value, and never a retry.
    r['generated_tokens'] = 96
    r['observed_generated_tokens'] = None
    r['token_cap'] = 96
    r['usage_accounting'] = 'upper_bound'
    r['recovery_reason'] = 'Legacy HTTP timeout; model returned no response; one call charged at full 96-token bound'
    validate_budget(r, True)
    evidence_rows(indexed[key], r, manifest)

    new_state = copy.deepcopy(state)
    new_state['fingerprint'] = new_fp
    new_state['records'][key] = r
    new_state['inflight'] = None
    new_state['status'] = 'PAUSED'
    new_state.pop('last_error', None)
    new_state.pop('last_worker_result', None)
    new_state.pop('output_sha256', None)
    saved = list(new_state['records'].values())
    new_state['metrics'] = {
        'completed': len(saved),
        'total': len(ids),
        'statuses': dict(Counter(x['status'] for x in saved)),
        'model_calls_known': sum(x.get('model_calls') or 0 for x in saved),
        'generated_tokens_known': sum(x.get('generated_tokens') or 0 for x in saved if x.get('usage_accounting')!='upper_bound'),
        'generated_tokens_reserved_upper_bound': sum(x.get('generated_tokens') or 0 for x in saved if x.get('usage_accounting')=='upper_bound'),
        'reserved_upper_bound_calls': sum(x.get('usage_accounting') == 'upper_bound' for x in saved),
        'unknown_usage': sum(x.get('generated_tokens') is None or x.get('model_calls') is None for x in saved),
    }
    new_state['migration_audit'] = {
        'type': 'legacy_timeout_to_reserved_upper_bound',
        'original_checkpoint_sha256': __import__('hashlib').sha256(old_bytes).hexdigest(),
        'previous_record_count': len(recorded),
        'sealed_timeout_calls': 1,
        'generation_cap': 96,
        'actual_tokens_observed': False,
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(new_state, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    print('MIGRATION: PASS')
    print('Original checkpoint unchanged:', original)
    print('New checkpoint:', destination)
    print('Retained responses:', len(recorded))
    print('Previously interrupted call sealed (no retry): 1')
    print('Accounting: one call, maximum 96 tokens; actual generated tokens UNKNOWN')
    print('Recorded total:', len(new_state['records']), '/', len(ids))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', required=True)
    p.add_argument('--from-checkpoint', required=True)
    p.add_argument('--to-checkpoint', required=True)
    p.add_argument('--timeout', type=int, default=90)
    a = p.parse_args()
    return migrate(a.data, a.from_checkpoint, a.to_checkpoint, a.timeout)


if __name__ == '__main__':
    raise SystemExit(main())
