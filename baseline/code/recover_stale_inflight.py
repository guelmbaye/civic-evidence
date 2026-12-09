"""Recover a stale RUNNING checkpoint after operator interruption.

Never infer an interrupted Test answer, never retry an inflight question, and
never edit the source checkpoint. Requires confirmed idle Ollama and an
exclusive checkpoint lock, validates original records, creates a new checkpoint.
This script is not part of the runner's code fingerprint.
"""
import argparse
import copy
import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def _sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _check_ollama_idle():
    try:
        p = subprocess.run(['ollama', 'ps'], capture_output=True, text=True,
                           timeout=15, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('Cannot verify Ollama idle; recovery refused') from exc
    lines = [x.strip() for x in p.stdout.splitlines() if x.strip()]
    if not lines or not lines[0].startswith('NAME') or len(lines) != 1:
        raise RuntimeError('Ollama is active or process status is ambiguous; recovery refused')


def recover(data_dir, source, destination, timeout=90, *, idle_check=True):
    # Import canonical runtime functions, but do not run any model inference.
    from gate0 import rows
    from competition_engine import questions
    from competition_runner import (evidence_rows, fingerprint, summarize,
                                    template_ids, validate_budget, verify_model)

    source = Path(source).resolve()
    destination = Path(destination).resolve()
    data_dir = Path(data_dir).resolve()
    if source == destination or destination.exists():
        raise FileExistsError('Destination must be a new, nonexistent checkpoint path')
    if not source.is_file():
        raise FileNotFoundError('Source checkpoint missing')
    if idle_check:
        _check_ollama_idle()

    lock = source.with_name(source.name + '.lock')
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError('Source checkpoint locked: another runner may be active') from exc
    try:
        with os.fdopen(fd, 'w', encoding='ascii') as file:
            file.write('stale_checkpoint_recovery\n')

        original_bytes = source.read_bytes()
        state = json.loads(original_bytes)
        if state.get('status') != 'RUNNING':
            raise ValueError('Expected stale RUNNING state')
        if state.get('last_error') or state.get('last_worker_result') is not None:
            raise ValueError('Pending worker diagnostic must be handled separately')
        if not isinstance(state.get('records'), dict):
            raise ValueError('Invalid checkpoint records')
        if not isinstance(state.get('fingerprint'), dict):
            raise ValueError('Missing checkpoint fingerprint')
        prev_fp = state['fingerprint']
        if prev_fp.get('split') != 'Test' or prev_fp.get('live') is not True:
            raise ValueError('Expected official live Test checkpoint')
        if prev_fp.get('timeout') != timeout:
            raise ValueError('Timeout mismatch; use the checkpoint-original value')

        qs = questions(data_dir, 'Test')
        ids = template_ids(data_dir, qs, 'Test')
        if len(ids) != 600 or state.get('ids') != ids:
            raise ValueError('Test IDs/order changed or count is not 600')
        current_fp = fingerprint(data_dir, 'Test', True, verify_model(), timeout)
        if prev_fp != current_fp:
            raise ValueError('Runner, model, inputs, dependencies or OCR/raster config changed')

        recorded = state['records']
        inflight = state.get('inflight')
        count = len(recorded)
        if not 0 < count < len(ids):
            raise ValueError('Unexpected saved record count')
        if list(recorded) != ids[:count] or inflight != ids[count]:
            raise ValueError('Inflight must be the single next unrecorded Test ID')
        if inflight in recorded:
            raise ValueError('Inflight question already saved')

        manifest = {}
        for item in rows(data_dir / 'SourceManifest.csv'):
            sid = item['Source_ID']
            if sid in manifest:
                raise ValueError('Duplicate source manifest ID')
            manifest[sid] = item
        by_id = {q['ID']: q for q in qs}
        for question_id, result in recorded.items():
            if (not isinstance(result, dict) or result.get('id') != question_id
                    or result.get('split') != 'Test'):
                raise ValueError('Saved result identity mismatch')
            validate_budget(result, True)
            evidence_rows(by_id[question_id], result, manifest)

        # An inflight marker only proves that worker *may* have been called.
        # Charge one full bounded request, preserve the distinction from actual metering.
        sealed = {
            'id': inflight,
            'split': 'Test',
            'status': 'UNRESOLVED',
            'answer': None,
            'route': 'interrupted_unobserved',
            'error': 'Interrupted RUNNING state; worker result unavailable; no retry',
            'model_calls': 1,
            'generated_tokens': 96,
            'token_cap': 96,
            'usage_accounting': 'upper_bound',
            'observed_generated_tokens': None,
            'raw_response': None,
            'seconds': None,
            'recovery_reason': 'Conservative cap for a possibly started request; actual usage unknown',
        }
        validate_budget(sealed, True)
        evidence_rows(by_id[inflight], sealed, manifest)
        next_state = copy.deepcopy(state)
        next_state['records'][inflight] = sealed
        next_state['inflight'] = None
        next_state['status'] = 'PAUSED'
        next_state.pop('last_error', None)
        next_state.pop('last_worker_result', None)
        next_state.pop('output_sha256', None)
        next_state['metrics'] = summarize(next_state['records'], len(ids))
        next_state['stale_interruption_audit'] = {
            'type': 'interrupted_inflight_to_reserved_upper_bound',
            'source_checkpoint_sha256': _sha_bytes(original_bytes),
            'source_record_count': count,
            'sealed_questions': 1,
            'reserved_calls': 1,
            'generated_tokens_upper_bound': 96,
            'actual_generated_tokens_observed': False,
            'interruption_details': 'Operator interrupted without a persisted worker result',
            'recovered_at_utc': datetime.now(timezone.utc).isoformat(),
        }

        if source.read_bytes() != original_bytes:
            raise RuntimeError('Source checkpoint changed during recovery')
        destination.parent.mkdir(parents=True, exist_ok=True)
        new_fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(new_fd, 'w', encoding='utf-8', newline='\n') as file:
                json.dump(next_state, file, indent=2, ensure_ascii=False, allow_nan=False)
                file.write('\n')
                file.flush()
                os.fsync(file.fileno())
            reopened = json.loads(destination.read_text(encoding='utf-8'))
            if reopened['records'] != next_state['records'] or reopened['status'] != 'PAUSED' or reopened['inflight'] is not None:
                raise RuntimeError('New checkpoint failed validation')
            if source.read_bytes() != original_bytes:
                raise RuntimeError('Source changed after new checkpoint write')
        except Exception:
            destination.unlink(missing_ok=True)
            raise

        print('STALE INFLIGHT RECOVERY: PASS')
        print('Original checkpoint SHA256:', _sha_bytes(original_bytes))
        print('Original checkpoint preserved:', source)
        print('New checkpoint:', destination)
        print('Retained existing results:', count)
        print('Interrupted question sealed without retry:', 1)
        print('Saved total:', len(next_state['records']), '/', len(ids))
        print('Reserved usage: 1 possibly issued call / at most 96 generated tokens')
        print('Actual tokens for interrupted question: UNKNOWN (not measured)')
        print('No model calls issued by recovery')
        return 0
    finally:
        lock.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', required=True)
    p.add_argument('--from-checkpoint', required=True)
    p.add_argument('--to-checkpoint', required=True)
    p.add_argument('--timeout', type=int, default=90)
    a = p.parse_args()
    return recover(a.data, a.from_checkpoint, a.to_checkpoint, a.timeout)


if __name__ == '__main__':
    raise SystemExit(main())
