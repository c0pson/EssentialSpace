# Matcher benchmark

Dataset: `eval/data/synthetic`, 40 screenshot/note pairs, 8 kinds. Chance level for R@1: 0.025; for AUC: 0.5.

| Model | AUC | AUC same kind | Img→note R@1 | R@5 | Note→img R@1 | MRR | Matching % | Other % | Gap (pp) | Best threshold (acc.) | Embed ms img / text |
|---|---|---|---|---|---|---|---|---|---|---|---|
| jinaai/jina-clip-v2 | 0.997 | 0.991 | 0.95 | 1.00 | 0.95 | 0.97 | 68.8 ± 2.7 | 57.3 ± 3.2 | 11.4 | 64.1% (98%) | 274 / 69 (cuda) |
| openai/clip-vit-base-patch32 | 0.936 | 0.869 | 0.55 | 0.80 | 0.68 | 0.67 | 64.4 ± 2.5 | 59.5 ± 2.0 | 4.9 | 61.9% (89%) | 38 / 7 (cuda) |
