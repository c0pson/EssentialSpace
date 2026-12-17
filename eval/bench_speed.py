"""Speed benchmark: how long each step of a capture takes, per performance profile, and what it costs.

Runs the app's own pipeline code (vision -> note -> matcher -> tagger, as backend/process.py
does) on the dataset's screenshots once per profile, and records:

    seconds per step and in total, cold (first capture, models loading) and warm
    Ollama token counts and speeds (prompt and generation tokens per second)
    GPU busy % and VRAM (AMD, from sysfs), CPU % of the whole machine, sampled 4x a second
    peak memory of the capturing process

Each profile runs in a fresh worker process, as a real capture does (its nice level can't be
undone), after Ollama has unloaded the models, so the first image of each profile is a
true cold start. The notes database is a throwaway copy: your own notes are not touched.

    python eval/bench_speed.py                              # all four profiles, 10 images each
    python eval/bench_speed.py --profiles gentle balanced --images 20
    python eval/bench_speed.py --note-model llama3.2:latest  # try another note/tagger model
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from common import (DEFAULT_DATASET, ROOT, SERIES, TEXT, TEXT_2, chart_style, display_path, load_dataset, markdown_table,
                    results_dir)

STEPS = ["vision", "note", "matcher", "tagger"]
STEP_LABELS = {"matcher_load": "Matcher model load", "vision": "Vision (screenshot → description)",
               "note": "Note writing", "matcher": "Matcher (relevance)", "tagger": "Tagger"}


# =============================================================================================
# Worker: one profile, in its own process.

class _OllamaRecorder:
    """Wraps ollama.chat to keep each response's timings, tagged with the current step."""

    def __init__(self):
        import ollama
        self.ollama = ollama
        self.original = ollama.chat
        self.step = ""
        self.calls: list[dict] = []
        ollama.chat = self._chat

    def _chat(self, *args, **kwargs):
        response = self.original(*args, **kwargs)
        ns = 1e9
        self.calls.append({
            "step": self.step,
            "load_s": (response.load_duration or 0) / ns,
            "prompt_tokens": response.prompt_eval_count or 0,
            "prompt_s": (response.prompt_eval_duration or 0) / ns,
            "gen_tokens": response.eval_count or 0,
            "gen_s": (response.eval_duration or 0) / ns,
        })
        return response

    def take(self, step: str) -> dict:
        mine = [c for c in self.calls if c["step"] == step]
        self.calls = [c for c in self.calls if c["step"] != step]
        return {key: sum(c[key] for c in mine) for key in ("load_s", "prompt_tokens", "prompt_s",
                                                           "gen_tokens", "gen_s")} | {"llm_calls": len(mine)}


def run_worker(args) -> None:
    from PIL import Image

    from backend.config import ConfigParser
    from backend.database.database import NoteDatabase
    from backend.performance import PROFILES, lower_priority
    import backend.agents.matcher as matcher
    import backend.agents.note_generator as note_generator
    import backend.agents.vision as vision
    from backend.agents.tagger import Tagger
    from backend.process import _build_note_prompt, _to_png_bytes

    config = ConfigParser(Path(args.config))
    config._performance = args.profile  # this run only; never written back to the file
    performance = PROFILES[args.profile]
    lower_priority(performance)

    recorder = _OllamaRecorder()
    database = NoteDatabase(Path(args.database))
    items = load_dataset(Path(args.dataset))[:args.images]
    out = open(args.rows, "a", encoding="utf-8")

    def emit(row: dict) -> None:
        out.write(json.dumps({"profile": args.profile, **row}) + "\n")
        out.flush()

    def timed(step: str, image_id: str, cold: bool, fn):
        recorder.step = step
        start = time.time()
        started = time.perf_counter()
        result = fn()
        seconds = time.perf_counter() - started
        emit({"image": image_id, "cold": cold, "step": step, "start": start, "end": time.time(),
              "seconds": seconds, **recorder.take(step)})
        return result

    # Every capture is a new process, so the matcher model loads every time: measured on its own.
    matcher_agent = matcher.create_agent(config)
    timed("matcher_load", "-", True, matcher_agent._ensure_loaded)
    vision_agent = vision.create_agent(config)
    note_agent = note_generator.create_agent(config)
    tagger = Tagger(database, config=config)

    for n, item in enumerate(items):
        cold = n == 0
        with Image.open(item.image) as img:
            image = img.convert("RGB")
        if hasattr(vision_agent, "start_note"):  # one agent for all images: no chat history between them
            vision_agent.start_note()
            note_agent.start_note()

        def describe():
            small = image.copy()
            small.thumbnail((performance.image_max_side, performance.image_max_side), Image.Resampling.LANCZOS)
            return vision_agent.generate("Describe this image.", images=[_to_png_bytes(small)])

        description = timed("vision", item.id, cold, describe)
        note = timed("note", item.id, cold, lambda: note_agent.generate(_build_note_prompt(item.user_note, description)))
        relevance = timed("matcher", item.id, cold, lambda: matcher_agent.correlate_percent(image, note))
        tag = timed("tagger", item.id, cold, lambda: tagger.tag(note))
        database.add_note(image, item.user_note, note, description, relevance, tag=tag)
        emit({"image": item.id, "cold": cold, "step": "output", "relevance": relevance, "tag": tag,
              "note_chars": len(note), "description_chars": len(description)})
        print(f"   [{args.profile}] {n + 1}/{len(items)} {item.id}: relevance {relevance}%, tag {tag}", flush=True)

    vram = {}
    try:
        for model in recorder.ollama.ps().models:
            vram[model.model] = {"size": model.size, "size_vram": model.size_vram}
    except Exception:
        pass
    peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    emit({"step": "process", "peak_rss_mb": peak_kb / 1024, "ollama_models": vram})


# =============================================================================================
# Parent: unload, spawn a worker per profile, sample the machine meanwhile.

def _amd_gpu() -> Path | None:
    for card in sorted(Path("/sys/class/drm").glob("card*/device")):
        if (card / "gpu_busy_percent").exists():
            return card
    return None


class Sampler(threading.Thread):
    """GPU busy %, VRAM used and machine CPU % every 0.25 s."""

    def __init__(self):
        super().__init__(daemon=True)
        import psutil
        self.psutil = psutil
        self.gpu = _amd_gpu()
        self.samples: list[tuple[float, float | None, float | None, float]] = []
        self.stop = threading.Event()

    def _read(self, name: str) -> float | None:
        try:
            return float((self.gpu / name).read_text())
        except (OSError, ValueError, TypeError):
            return None

    def run(self) -> None:
        self.psutil.cpu_percent(None)
        while not self.stop.wait(0.25):
            vram = self._read("mem_info_vram_used")
            self.samples.append((time.time(), self._read("gpu_busy_percent"),
                                 vram / 2**30 if vram is not None else None, self.psutil.cpu_percent(None)))

    def window(self, start: float, end: float) -> dict:
        inside = [s for s in self.samples if start <= s[0] <= end]
        gpu = [s[1] for s in inside if s[1] is not None]
        vram = [s[2] for s in inside if s[2] is not None]
        cpu = [s[3] for s in inside]
        return {"gpu_busy_mean": statistics.fmean(gpu) if gpu else None,
                "vram_peak_gb": max(vram) if vram else None,
                "cpu_mean": statistics.fmean(cpu) if cpu else None}


def unload_ollama_models() -> None:
    import ollama
    try:
        for model in ollama.ps().models:
            ollama.generate(model=model.model, keep_alive=0)
    except Exception as error:
        print(f"Could not unload Ollama models: {error}", file=sys.stderr)


def check_models(config_path: Path) -> None:
    import ollama
    from backend.config import ConfigParser
    have = {m.model for m in ollama.list().models}
    missing = sorted({spec["name"] for spec in ConfigParser(config_path).get_models().values()
                      if spec["source"] == "ollama" and spec["name"] not in have})
    if missing:
        raise SystemExit("Not in Ollama yet: " + ", ".join(missing) + "\nPull with: "
                         + " && ".join(f"ollama pull {m}" for m in missing)
                         + "\nor benchmark with models you have: --vision-model / --note-model.")


def make_config(args, folder: Path) -> Path:
    """A config.toml for the run: the app's models, unless overridden on the command line."""
    from backend.config import ConfigParser, _config_text
    from backend.paths import APP_DIR_NAME, _SOURCE_ROOT, _base
    source = args.config
    if source is None:  # the app's config, found without creating or migrating anything
        source = next((p for p in (_base("config") / APP_DIR_NAME / "config.toml", _SOURCE_ROOT / "config.toml")
                       if p.is_file()), None)
    if source is not None:
        models = {key: dict(spec) for key, spec in ConfigParser(source).get_models().items()}
    else:
        from backend.config import DEFAULT_CONFIG
        models = {key: dict(spec) for key, spec in DEFAULT_CONFIG["user_model_config"].items()}
    if args.vision_model:
        models["vision"] = {"name": args.vision_model, "source": "ollama"}
    if args.note_model:
        models["note_generation"] = {"name": args.note_model, "source": "ollama"}
        models["tagger"] = {"name": args.note_model, "source": "ollama"}
    path = folder / "config.toml"
    path.write_text(_config_text(models, "gentle"), encoding="utf-8")
    return path


def summarise(rows: list[dict], sampler: Sampler, profiles: list[str]) -> tuple[list[dict], dict]:
    timed = [r for r in rows if "seconds" in r]
    for r in timed:
        r.update(sampler.window(r["start"], r["end"]))
    summary = []
    extras = {}
    for profile in profiles:
        mine = [r for r in timed if r["profile"] == profile]
        if not mine:
            continue
        warm = [r for r in mine if not r["cold"] and r["step"] in STEPS]
        cold = [r for r in mine if r["cold"] and r["step"] in STEPS]
        images = sorted({r["image"] for r in warm})
        per_image = [sum(r["seconds"] for r in warm if r["image"] == i) for i in images]
        load = next((r["seconds"] for r in mine if r["step"] == "matcher_load"), float("nan"))
        entry = {"profile": profile, "images_warm": len(images), "matcher_load_s": load,
                 "cold_total_s": sum(r["seconds"] for r in cold),
                 "warm_total_mean_s": statistics.fmean(per_image) if per_image else float("nan"),
                 "warm_total_sd_s": statistics.stdev(per_image) if len(per_image) > 1 else 0.0}
        for step in STEPS:
            values = [r["seconds"] for r in warm if r["step"] == step]
            entry[f"{step}_mean_s"] = statistics.fmean(values) if values else float("nan")
        for step in ("vision", "note"):
            steps = [r for r in warm if r["step"] == step]
            gen_s = sum(r.get("gen_s", 0) for r in steps)
            prompt_s = sum(r.get("prompt_s", 0) for r in steps)
            entry[f"{step}_gen_tok_s"] = sum(r.get("gen_tokens", 0) for r in steps) / gen_s if gen_s else None
            entry[f"{step}_prompt_tok_s"] = sum(r.get("prompt_tokens", 0) for r in steps) / prompt_s if prompt_s else None
        start = min(r["start"] for r in warm) if warm else 0
        end = max(r["end"] for r in warm) if warm else 0
        entry.update(sampler.window(start, end))
        process = next((r for r in rows if r["profile"] == profile and r["step"] == "process"), {})
        entry["peak_rss_mb"] = process.get("peak_rss_mb")
        extras[profile] = process.get("ollama_models", {})
        summary.append(entry)
    return summary, extras


def _fmt(value, spec=".1f", none="–"):
    return none if value is None or value != value else format(value, spec)


def write_reports(out: Path, rows: list[dict], summary: list[dict], extras: dict, meta: dict) -> None:
    with open(out / "steps.csv", "w", newline="") as file:
        fields = ["profile", "image", "cold", "step", "seconds", "llm_calls", "load_s", "prompt_tokens", "prompt_s",
                  "gen_tokens", "gen_s", "gpu_busy_mean", "vram_peak_gb", "cpu_mean"]
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(r for r in rows if "seconds" in r)
    with open(out / "outputs.csv", "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=["profile", "image", "relevance", "tag", "note_chars",
                                                  "description_chars"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(r for r in rows if r["step"] == "output")
    with open(out / "summary.csv", "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    (out / "summary.json").write_text(json.dumps({"meta": meta, "profiles": summary, "ollama_models": extras},
                                                 indent=2), encoding="utf-8")

    time_rows = [[s["profile"], f"{_fmt(s['warm_total_mean_s'])} ± {_fmt(s['warm_total_sd_s'])}",
                  *(_fmt(s[f"{step}_mean_s"], ".2f") for step in STEPS), _fmt(s["cold_total_s"]),
                  _fmt(s["matcher_load_s"])] for s in summary]
    load_rows = [[s["profile"], _fmt(s["gpu_busy_mean"], ".0f"), _fmt(s["vram_peak_gb"], ".1f"),
                  _fmt(s["cpu_mean"], ".0f"), _fmt(s["peak_rss_mb"], ".0f"),
                  _fmt(s["vision_gen_tok_s"]), _fmt(s["note_gen_tok_s"]), _fmt(s["note_prompt_tok_s"], ".0f")]
                 for s in summary]
    text = [
        "# Speed benchmark", "",
        f"{meta['images']} screenshots ({meta['resolution']}) per profile, from `{meta['dataset']}`. "
        f"Machine: {meta['machine']}. Models: vision `{meta['models']['vision']}`, notes and tags "
        f"`{meta['models']['note_generation']}`, matcher `{meta['models']['matcher']}`.", "",
        "## Time per capture (seconds)", "",
        "Warm = models already loaded (mean ± SD over images 2..N). Cold = the first capture of a profile, "
        "loading the Ollama models. The matcher model loads in every capture (each capture is a new process), "
        "so a real capture takes warm total + matcher load.", "",
        markdown_table(["Profile", "Warm total", *(STEP_LABELS[s] for s in STEPS), "Cold total", "Matcher load"],
                       time_rows), "",
        "## Load on the machine (warm captures)", "",
        markdown_table(["Profile", "GPU busy %", "VRAM peak GB", "CPU % (machine)", "Peak RAM MB (process)",
                        "Vision tok/s", "Note tok/s", "Note prompt tok/s"], load_rows), "",
    ]
    (out / "summary.md").write_text("\n".join(text), encoding="utf-8")
    print("\n" + "\n".join(text))


# ---------------------------------------------------------------------------------------------
# Charts

def chart_breakdown(plt, summary: list[dict], path: Path) -> None:
    """Horizontal stacked bars: where a warm capture's time goes, per profile."""
    import numpy as np
    profiles = [s["profile"] for s in summary][::-1]
    by = {s["profile"]: s for s in summary}
    fig, ax = plt.subplots(figsize=(9, 1.0 + 0.7 * len(profiles)))
    left = np.zeros(len(profiles))
    for colour, step in zip(SERIES, STEPS):
        values = np.array([by[p][f"{step}_mean_s"] for p in profiles])
        ax.barh(profiles, values, left=left, height=0.5, color=colour, label=STEP_LABELS[step],
                edgecolor="white", linewidth=2)
        left += values
    for y, total in enumerate(left):
        ax.text(total + left.max() * 0.01, y, f"{total:.1f} s", va="center", color=TEXT, fontsize=10)
    ax.set_xlim(0, left.max() * 1.12)
    ax.set_xlabel("Seconds per capture, models loaded (mean)")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncols=2, fontsize=9)
    ax.set_title("Where a capture's time goes", pad=44)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def chart_load(plt, summary: list[dict], path: Path) -> None:
    """Grouped bars on one 0-100 % axis: GPU busy vs machine CPU, per profile."""
    import numpy as np
    profiles = [s["profile"] for s in summary]
    x = np.arange(len(profiles))
    series = [("gpu_busy_mean", "GPU busy"), ("cpu_mean", "CPU (whole machine)")]
    fig, ax = plt.subplots(figsize=(7, 3.8))
    for i, (colour, (key, label)) in enumerate(zip(SERIES, series)):
        values = [s[key] if s[key] is not None else 0 for s in summary]
        bars = ax.bar(x + (i - 0.5) * 0.36, values, 0.33, color=colour, label=label, edgecolor="white", linewidth=2)
        ax.bar_label(bars, labels=[f"{v:.0f}%" for v in values], padding=3, fontsize=9, color=TEXT)
    ax.set_xticks(x, profiles)
    ax.set_ylim(0, 110)
    ax.set_ylabel("Mean utilisation during warm captures (%)")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncols=2)
    ax.set_title("How hard each profile pushes the machine", pad=30)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def chart_timeline(plt, rows: list[dict], sampler: Sampler, path: Path) -> None:
    """GPU busy % over the whole run, one panel per profile, steps shaded underneath."""
    timed = [r for r in rows if "seconds" in r and r["step"] in STEPS]
    profiles = list(dict.fromkeys(r["profile"] for r in timed))
    if not profiles or all(s[1] is None for s in sampler.samples):
        return
    fig, axes = plt.subplots(len(profiles), 1, figsize=(10, 1.9 * len(profiles) + 0.6), squeeze=False)
    colours = dict(zip(STEPS, SERIES))
    for ax, profile in zip(axes[:, 0], profiles):
        mine = [r for r in timed if r["profile"] == profile]
        t0, t1 = min(r["start"] for r in mine), max(r["end"] for r in mine)
        for r in mine:
            ax.axvspan(r["start"] - t0, r["end"] - t0, color=colours[r["step"]], alpha=0.18, linewidth=0)
        points = [(s[0] - t0, s[1]) for s in sampler.samples if t0 <= s[0] <= t1 and s[1] is not None]
        ax.plot([p[0] for p in points], [p[1] for p in points], color=TEXT_2, linewidth=1.2)
        ax.set_ylim(0, 105)
        ax.set_xlim(0, t1 - t0)
        ax.set_ylabel("GPU %")
        ax.set_title(profile, fontsize=11)
    axes[-1, 0].set_xlabel("Seconds since the profile's first capture")
    from matplotlib.patches import Patch
    handles = [Patch(color=colours[s], alpha=0.35, label=STEP_LABELS[s]) for s in STEPS]
    axes[0, 0].legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.25), ncols=4, fontsize=9)
    fig.suptitle("GPU load during the captures", x=0.02, ha="left", fontweight="bold", color=TEXT)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------------------------------------

def machine_description() -> str:
    import platform
    cpu = platform.processor() or platform.machine()
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    gpu = ""
    try:
        import torch
        if torch.cuda.is_available():
            gpu = ", " + torch.cuda.get_device_name(0)
    except Exception:
        pass
    import psutil
    return f"{cpu} ({os.cpu_count()} threads), {psutil.virtual_memory().total / 2**30:.0f} GB RAM{gpu}"


def main() -> None:
    from backend.performance import PROFILES

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--profiles", nargs="+", choices=list(PROFILES), default=["fast", "balanced", "gentle", "cpu"])
    parser.add_argument("--images", type=int, default=10, help="screenshots per profile (default 10; the first is cold)")
    parser.add_argument("--config", type=Path, help="config.toml to take the models from (default: the app's)")
    parser.add_argument("--vision-model", help="Ollama model to use for vision instead")
    parser.add_argument("--note-model", help="Ollama model to use for notes and tags instead")
    parser.add_argument("--out", type=Path, help="results folder (default: eval/results/speed-<time>)")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--profile", help=argparse.SUPPRESS)
    parser.add_argument("--rows", help=argparse.SUPPRESS)
    parser.add_argument("--database", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        run_worker(args)
        return

    out = results_dir("speed", args.out)
    config_path = make_config(args, out)
    check_models(config_path)
    items = load_dataset(args.dataset)[:args.images]
    if len(items) < 2:
        raise SystemExit("Need at least 2 images: the first one of each profile is the cold start.")
    from PIL import Image
    with Image.open(items[0].image) as img:
        resolution = f"{img.width}x{img.height}"

    rows_file = out / "rows.jsonl"
    rows_file.unlink(missing_ok=True)
    sampler = Sampler()
    sampler.start()
    print(f"{len(items)} images x {len(args.profiles)} profiles; results in {out}", flush=True)
    with tempfile.TemporaryDirectory() as scratch:
        for profile in args.profiles:
            print(f"\n== {profile}", flush=True)
            unload_ollama_models()
            time.sleep(2)
            database = Path(scratch) / f"{profile}.db"  # fresh per profile: tagging starts from no tags each time
            subprocess.run([sys.executable, __file__, "--worker", "--profile", profile, "--rows", str(rows_file),
                            "--database", str(database), "--dataset", str(args.dataset),
                            "--images", str(args.images), "--config", str(config_path)],
                           check=True, cwd=ROOT)
    sampler.stop.set()

    rows = [json.loads(line) for line in rows_file.read_text().splitlines() if line.strip()]
    summary, extras = summarise(rows, sampler, args.profiles)
    from backend.config import ConfigParser
    models = {key: spec["name"] for key, spec in ConfigParser(config_path).get_models().items()}
    meta = {"dataset": display_path(args.dataset), "images": len(items), "resolution": resolution,
            "machine": machine_description(), "models": models}
    write_reports(out, rows, summary, extras, meta)
    with open(out / "gpu_samples.csv", "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["time", "gpu_busy_percent", "vram_used_gb", "cpu_percent"])
        writer.writerows(sampler.samples)

    plt = chart_style()
    if plt is None:
        print("\nmatplotlib not installed: no charts (pip install matplotlib).")
        return
    chart_breakdown(plt, summary, out / "time_breakdown.png")
    chart_load(plt, summary, out / "machine_load.png")
    chart_timeline(plt, rows, sampler, out / "gpu_timeline.png")
    print(f"\nCharts and tables in {out}")


if __name__ == "__main__":
    main()
