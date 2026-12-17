# Speed benchmark

3 screenshots (1920x1080) per profile, from `eval/data/synthetic`. Machine: AMD Ryzen 5 7500F 6-Core Processor (12 threads), 31 GB RAM, AMD Radeon RX 9060 XT. Models: vision `qwen3-vl:2b-instruct`, notes and tags `llama3.2:latest`, matcher `jinaai/jina-clip-v2`.

## Time per capture (seconds)

Warm = models already loaded (mean ± SD over images 2..N). Cold = the first capture of a profile, loading the Ollama models. The matcher model loads in every capture (each capture is a new process), so a real capture takes warm total + matcher load.

| Profile | Warm total | Vision (screenshot → description) | Note writing | Matcher (relevance) | Tagger | Cold total | Matcher load |
|---|---|---|---|---|---|---|---|
| balanced | 4.5 ± 0.0 | 2.26 | 1.84 | 0.29 | 0.15 | 12.4 | 15.7 |
| gentle | 44.9 ± 2.3 | 12.90 | 4.42 | 27.03 | 0.53 | 48.6 | 12.3 |

## Load on the machine (warm captures)

| Profile | GPU busy % | VRAM peak GB | CPU % (machine) | Peak RAM MB (process) | Vision tok/s | Note tok/s | Note prompt tok/s |
|---|---|---|---|---|---|---|---|
| balanced | 92 | 11.6 | 42 | 5517 | 155.1 | 115.0 | 4218 |
| gentle | 13 | 4.2 | 89 | 5514 | 48.4 | 34.4 | 1017 |
