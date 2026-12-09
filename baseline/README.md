# Fallback submission (`baseline/`)

`submission.md` is our first Zindi submission, made on 21 November 2026 (public score 0.044849537).

- **Role:** `civic3/run.py` reads it, read-only, and copies its block for every question that no CIVIC-EVIDENCE tool covers. In the selected submissions this applies to 13 questions. Nothing else uses it.
- **SHA-256:** `f4cad18a7be07ef4fac1215ddebf20e860ed2d977571b35877be08e586e582a5`

## How it was produced

### Code

The code is in `code/`, in the exact versions that ran. The SHA-256 of each of the 16 modules matches the `fingerprint.code` entry recorded in the checkpoint.

### Engine

`competition_engine.solve` tries deterministic routes first:
- `universal_numeric`;
- the raster route;
- the `deterministic_v2` compiler;
- `structured_lookup`.

If none of them answers, it falls back to two steps:
1. BM25 retrieval over source passages.
2. One extractive call to `qwen3:1.7b` (`extended_evidence.select`).
   - The model must copy an exact quotation from a candidate passage, or abstain.
   - Limits: one call and 96 generated tokens per question; temperature 0, seed 42.

### Runner

`competition_runner.py` keeps a checkpoint after every question. `code/continue-zindi.ps1` ran it in batches of 25, with `CIVIC_ENABLE_RASTER=1` and `CIVIC_ENABLE_OCR=1`:

```bash
python baseline/code/competition_runner.py --data data --split Test --live --allow-test-inference \
  --checkpoint run/checkpoint.json --output run/submission.md [--resume] --max-questions 25 --timeout 90
```

### Recoveries recorded in the checkpoint

Two recoveries happened during the run:
- `migration_audit` (`code/migrate_checkpoint.py`): one legacy worker timeout, charged as one reserved call of 96 tokens.
- `stale_interruption_audit` (`code/recover_stale_inflight.py`): one operator interruption. The question was sealed as unresolved, with one reserved call of 96 tokens.

### Totals (checkpoint metrics)

- 600 of 600 questions processed:
  - 377 extractive candidates;
  - 160 abstentions;
  - 63 unresolved.
- 449 model calls.
- 17,760 generated tokens measured, plus 192 reserved.

## Environment recorded in the checkpoint

| Item | Versions |
|---|---|
| Python | 3.15.2 |
| Packages | openpyxl 3.1.5, shapely 2.2.0, pyproj 3.8.0, pypdf 5.9.0, python-docx 1.2.0, defusedxml 0.7.1 (see `requirements.txt`) |
| Raster route | rasterio 1.5.2, numpy 2.5.5, GDAL 3.12.2 |
| OCR route | pypdfium2 5.8.0, Pillow 12.3.0, Tesseract 5.3.0 with `eng.traineddata` (located through `CIVIC_TESSERACT` and `CIVIC_TESSDATA`, or `PATH`) |
| Model | `qwen3:1.7b`, digest `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`, 2,031,739,904 parameters |
| Inputs | `Test.csv` `19fb7bdc…`, `SourceManifest.csv` `73a79280…`, `SampleSubmission.md` `a216f7da…` |

## Verifying without calling the model

`checkpoint-telemetry-v2-recovered-69.json` holds every per-question result: route, evidence, raw model response and token counts. Rendering it with the runner's own `render()` function reproduces `submission.md` byte for byte:

```bash
pip install -r baseline/requirements.txt
python baseline/render_from_checkpoint.py --data data
```

Expected output: `sha256 f4cad18a…` followed by `MATCH`.

## Rerunning from scratch

Use the runner command above, without `--resume` on the first batch.
- A fresh run calls the model again. With temperature 0 and a fixed seed, results should match.
- They may differ for the two questions where the original run recorded a timeout or an interruption.
- `--resume` only accepts a checkpoint whose fingerprint (code, inputs, Python and package versions, model digest) is unchanged.
