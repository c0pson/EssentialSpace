# Evaluation

Benchmarks for the capture pipeline (vision → note → matcher → tagger). Each one writes a
results folder with a `summary.md` (tables, ready to paste into a report), CSV/JSON with
every measurement, and PNG charts.

```sh
.venv/bin/pip install -e ".[eval]"         # matplotlib + psutil
.venv/bin/python eval/make_dataset.py      # 40 synthetic screenshots + reference notes
.venv/bin/python eval/bench_matcher.py     # ~1 min
.venv/bin/python eval/bench_speed.py       # ~10-20 min: 4 profiles x 10 captures
```

## Dataset

`make_dataset.py` renders 40 screenshot-like images, 5 each of 8 kinds (code editor,
terminal, email, checklist, table, bar chart, chat, article), each with a reference note
saying what is in it. Same-kind screenshots look alike, so they are the hard cases for the
matcher. The content is known exactly, so no hand labelling is needed.

To use your own captures (real screenshots and the notes the app wrote for them):

```sh
.venv/bin/python eval/make_dataset.py --from-db ~/.local/share/EssentialSpace/essential_space.db
.venv/bin/python eval/bench_matcher.py --dataset eval/data/real
```

`eval/data/real/` is git-ignored: it holds your screenshots.

## Matcher benchmark: `bench_matcher.py`

The relevance score the app shows is the cosine similarity between the screenshot's and the
note's embeddings, mapped to 0-100 %. The benchmark scores every screenshot against every note
(N × N pairs) and asks whether a screenshot's own note scores highest.

| Metric | Meaning |
|---|---|
| AUC | Chance that a matching pair scores higher than a non-matching one (0.5 = guessing, 1 = perfect) |
| AUC same kind | The same, but only against notes of the same kind (code vs other code): the hard case |
| Image → note R@1 / R@5 | Share of screenshots whose own note is the top 1 / top 5 of all N notes |
| Note → image R@1 | The other direction |
| MRR | Mean of 1 / rank of the right note |
| Gap | Mean relevance of matching pairs minus that of non-matching pairs, in percentage points |
| Best threshold | The relevance % that best separates matching from non-matching, and its accuracy |

By default it compares the app's model (`jinaai/jina-clip-v2`) with a classic baseline,
`openai/clip-vit-base-patch32`. Choose others with `--model NAME:jina` or `--model NAME:clip`.

Charts: `score_distributions.png` (score histograms of matching / same-kind / other pairs),
`metrics.png` (metrics per model), `similarity_matrix.png` (the full N × N matrix).

## Speed benchmark: `bench_speed.py`

Runs the app's pipeline code on the screenshots once per performance profile (`fast`,
`balanced`, `gentle`, `cpu`), each in a fresh process after Ollama has unloaded its models:

- seconds per step, warm (models loaded) and cold (first capture of a profile)
- matcher model load time, paid by every real capture since each one is a new process
- Ollama tokens per second, prompt and generation
- GPU busy % and VRAM (AMD GPUs, from sysfs), CPU % of the whole machine, peak process RAM

The notes database is a temporary one, so your notes aren't touched. Options: `--profiles gentle balanced`,
`--images 20`, and `--note-model` / `--vision-model` to compare other Ollama models.

Charts: `time_breakdown.png` (where a capture's time goes, per profile), `machine_load.png`
(GPU vs CPU use per profile), `gpu_timeline.png` (GPU load over time, with the steps shaded).

Close other GPU-heavy programs while it runs: the GPU and CPU figures cover the whole machine.
