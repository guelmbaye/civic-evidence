# CIVIC-EVIDENCE

CIVIC-EVIDENCE answers city questions with evidence. It was built for the Phase 1 technical assessment of the **GenAI for Good Challenge: Cities Edition** (IEEE Humanitarian Technologies × UNDP), hosted on Zindi.

- **Zindi user:** `Guelmbaye` (team ENTSI)
- **Selected submissions:**

| Zindi ID | Git tag | Answers computed by tools | Public score |
|---|---|---|---|
| `6fmLu1Md` | `zindi-6fmLu1Md` | 583 / 600 | 0.913723958 |
| `paW3e9xZ` | `zindi-paW3e9xZ` | 587 / 600 | 0.89844618 |

- **License:** Apache 2.0 (see `LICENSE` and `NOTICE`).

## Approach: computation first, language second

1. **Tool families** (`civic3/fam_*.py`) recognise the supplied files by their content (columns, headers, structure), not by their names. They compute exact facts, and each fact carries its source ID and a verifiable location (sheet and cell, row, page, pixel window).
2. **Draft:** a draft answer is assembled from the computed facts.
3. **Rewrite:** one small open model rewrites the draft.
   - Model: `qwen3:1.7b` served by Ollama, with temperature 0, seed 42 and thinking off.
   - Usage: at most 2 calls and 640 generated tokens per question (limits: 15 calls and 12,000 tokens).
4. **Checker:** `core.check_answer` accepts the rewrite only if all of these hold. Otherwise the draft is kept.
   - every required number is present;
   - no number foreign to the facts or the question appears;
   - computed conclusions are kept word for word;
   - "yes", "no" and negations are unchanged;
   - new wording and length stay within bounds;
   - the first sentence stays first, and no sentence is repeated.
5. **Evidence:** every block ends with evidence lines `- SOURCE_ID | location | supported claim`. Lines are shortened along a fixed ladder to keep the file under 256 KiB.
6. **Fallback:** questions that no tool can answer keep their block from the read-only fallback file, `baseline/submission.md`. That file was produced by our earlier pipeline, kept in `baseline/code/`. `baseline/README.md` explains how to re-render it byte for byte from its recorded checkpoint.

No answer is hard-coded, and no behaviour depends on Test IDs: each tool reads the files listed for a question and computes from them. All readers use only the Python standard library:
- workbooks (XLSX, ODS);
- PDF text;
- GTFS;
- GeoJSON, GML, GeoPackage;
- GeoTIFF with DEFLATE or LZW;
- IFC;
- LAS and LAZ (LASzip pointwise v1 and layered v3).

## Repository layout

```text
civic3/core.py          questions, sources, facts, checker, evidence shortening
civic3/run.py           full run: facts, model rewrite, checks, submission files
civic3/assemble.py      re-assembles a finished run with another evidence profile (tag zindi-paW3e9xZ)
civic3/pdfdoc.py, ifcdoc.py, rastdoc.py, lazdoc.py    format readers
civic3/fam_*.py         tool families (transport, energy, greenery)
civic3/selftest*.py     self-tests on synthetic data, no competition data needed
civic3/README.md        development notes per iteration (French)
baseline/submission.md  read-only fallback for questions no tool covers (our first Zindi submission, 21 Nov 2026)
baseline/code/          the earlier pipeline that produced it, in the exact versions that ran
baseline/checkpoint-*.json, render_from_checkpoint.py, README.md   its recorded run and how to verify it
```

## Requirements

- Python 3.11 or newer, standard library only: nothing to install with pip.
- Only to re-render or rerun the fallback file (`baseline/`): the packages listed in `baseline/requirements.txt`.
- Ollama with `qwen3:1.7b` (`ollama pull qwen3:1.7b`), listening on `http://127.0.0.1:11434`. Model digest: `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7` (`ollama list` shows ID `8f68893c685c`).
- The competition data, which is not redistributed here. Download it from the Zindi competition page and place it as follows:

```text
data/Test.csv
data/SourceManifest.csv
data/sources/...      (paths as given in the File column of the manifest; sizes are checked)
```

## Reproducing the selected submissions

### `6fmLu1Md`

```bash
git checkout zindi-6fmLu1Md
python civic3/run.py --data data --baseline baseline/submission.md --out-dir out-24
```

- Submitted file: `out-24/candidate_model.md`.
- Expected console output: `réponses V3 : 583/583` and `VERDICT=PASS`.

### `paW3e9xZ`

```bash
git checkout zindi-paW3e9xZ
python civic3/run.py --data data --baseline baseline/submission.md --out-dir out-25
python civic3/assemble.py --data data --baseline baseline/submission.md --from out-25 --profile deux-lignes --budget 262000 --out-dir out-25-2lignes
```

- Submitted file: `out-25-2lignes/candidate_model.md`.
- Expected console output: `réponses V3 : 587/587`, then `VERDICT=PASS` twice.

### What each run writes

- `candidate_model.md`: the submission file.
- `candidate_facts.md`: the same answers without the model; it is deterministic.
- `review.md`: for each question, the tool used, the model's attempts and why each was accepted or rejected.
- `summary.json`: counts, file size and evidence shortening step.

### Notes on the model

Our original runs used `--reuse` to skip model calls when a block of facts had not changed. A run from scratch calls the model for every covered question.

With temperature 0 and a fixed seed, the rewrites should match ours. With another model build, wording may differ slightly; the checker still guarantees the content, or falls back to the computed facts. `--no-model` produces the facts-only answers.

### Self-tests

```bash
for f in civic3/selftest*.py; do python "$f"; done
```

- Each suite ends with `PASS n/n`.
- Tag `zindi-paW3e9xZ`: 26 suites and 585 checks.
- Tag `zindi-6fmLu1Md`: 23 suites.
- The tests write their own synthetic files (other names, values and layouts than the competition data) and include mutation checks.

## Notes

- **Scores and judge variability.** Five submissions with the same answer texts, differing only in evidence formatting or in 4 answers, scored between 0.882 and 0.914 on the public leaderboard. The LLM judge varies by about 0.01 to 0.02 between submissions.
- **Not covered.** 13 questions need reading an image (scanned map sheets, an image-only PDF, a map figure). They keep the fallback block.
- **Development.** CIVIC-EVIDENCE was built by Guelmbaye Firmin Djikoloum with the help of an AI coding assistant, under a verification protocol:
  - synthetic self-tests with mutation checks;
  - values recomputed independently with reference libraries (pyproj, shapely, rasterio, laspy, ifcopenshell), used for verification only and not by the pipeline;
  - identical drafts on Windows and Linux.

## License

Apache License 2.0. `civic3/lazdoc.py` is a Python translation of the LASzip decoding algorithms (Apache 2.0); see `NOTICE`.
