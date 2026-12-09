"""Re-render the fallback submission from the recorded checkpoint, without calling the model.

    python baseline/render_from_checkpoint.py --data data [--output rendered.md]

Uses the runner's own render() on the 600 recorded results and compares the SHA-256 with baseline/submission.md.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'code'))

import competition_runner as cr  # noqa: E402
from gate0 import rows  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--data', type=Path, required=True, help='competition data folder (Test.csv, SourceManifest.csv, sources/)')
    p.add_argument('--checkpoint', type=Path, default=HERE / 'checkpoint-telemetry-v2-recovered-69.json')
    p.add_argument('--expected', type=Path, default=HERE / 'submission.md')
    p.add_argument('--output', type=Path)
    a = p.parse_args()
    qs = cr.questions(a.data.resolve(), 'Test')
    manifest = {r['Source_ID']: r for r in rows(a.data / 'SourceManifest.csv')}
    state = json.loads(a.checkpoint.read_text(encoding='utf-8'))
    md = cr.render(qs, state['records'], manifest).encode('utf-8')
    if a.output:
        a.output.write_bytes(md)
    got = hashlib.sha256(md).hexdigest()
    want = hashlib.sha256(a.expected.read_bytes()).hexdigest()
    print(f'sha256 {got} ({len(md)} bytes)')
    print('MATCH' if got == want else f'DIFFERENT from {a.expected} ({want})')
    return 0 if got == want else 1


if __name__ == '__main__':
    sys.exit(main())
