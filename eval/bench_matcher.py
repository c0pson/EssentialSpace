"""Matcher benchmark: does the relevance score tell a screenshot's own note from other notes?

The app scores every note against its screenshot with an image/text embedding model
(jina-clip-v2) and shows it as "relevance" (0-100 %). This benchmark embeds every image
and every note of a dataset once, scores all N x N pairs, and measures:

    AUC          chance that a matching pair scores above a non-matching one (0.5 = coin flip)
    AUC (hard)   the same, against non-matching pairs of the same kind only (code vs code...)
    R@1 / R@5    image -> note: the right note is the best / among the 5 best of all N notes
    note -> img  the same in the other direction
    MRR          mean of 1 / rank of the right note
    score gap    mean relevance % of matching pairs minus that of non-matching pairs

    python eval/bench_matcher.py                                   # app's matcher + CLIP baseline
    python eval/bench_matcher.py --model jinaai/jina-clip-v2:jina  # just one model
    python eval/bench_matcher.py --dataset eval/data/real          # your own captures

Each --model is NAME:BACKEND, BACKEND being jina or clip (as in config.toml).
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

import numpy as np

from common import (DEFAULT_DATASET, SEQUENTIAL_BLUE, SERIES, TEXT, TEXT_2, chart_style, display_path, load_dataset,
                    markdown_table, results_dir)

DEFAULT_MODELS = ["jinaai/jina-clip-v2:jina", "openai/clip-vit-base-patch32:clip"]


def to_percent(cosine):
    """The app's relevance: cosine similarity mapped from [-1, 1] to [0, 100] (HuggingFaceProvider)."""
    return (cosine + 1.0) / 2.0 * 100.0


def auc(positive: np.ndarray, negative: np.ndarray) -> float:
    """Probability that a random positive outscores a random negative (ties count half)."""
    if not len(positive) or not len(negative):
        return float("nan")
    diff = positive[:, None] - negative[None, :]
    return float((diff > 0).mean() + 0.5 * (diff == 0).mean())


def rank_of_correct(similarity: np.ndarray) -> np.ndarray:
    """For each row, the 1-based rank of the diagonal entry among that row."""
    diagonal = np.diag(similarity)[:, None]
    return (similarity > diagonal).sum(axis=1) + 1


def best_threshold(positive: np.ndarray, negative: np.ndarray) -> tuple[float, float]:
    """The relevance % that best splits matching from non-matching pairs, and its balanced accuracy."""
    best = (0.0, 0.0)
    for t in np.unique(np.concatenate([positive, negative])):
        accuracy = ((positive >= t).mean() + (negative < t).mean()) / 2
        if accuracy > best[1]:
            best = (float(t), float(accuracy))
    return best


def embed_all(name: str, backend: str, items, device: str | None):
    from PIL import Image
    from backend.providers.hf import ClipBackend, HuggingFaceProvider, JinaBackend

    backend_cls = {"jina": JinaBackend, "clip": ClipBackend}[backend]
    provider = HuggingFaceProvider(model=name, backend=backend_cls, device=device)
    started = time.perf_counter()
    model = provider._ensure_loaded()
    load_s = time.perf_counter() - started

    image_s, text_s, images, texts = [], [], [], []
    for item in items:
        with Image.open(item.image) as img:
            picture = img.convert("RGB")
        started = time.perf_counter()
        images.append(model.embed_image(picture).float().cpu().numpy()[0])
        image_s.append(time.perf_counter() - started)
        started = time.perf_counter()
        texts.append(model.embed_text(item.note).float().cpu().numpy()[0])
        text_s.append(time.perf_counter() - started)

    timing = {"device": provider._device, "load_s": load_s,
              "image_ms": 1000 * float(np.median(image_s)), "text_ms": 1000 * float(np.median(text_s))}
    return np.stack(images), np.stack(texts), timing


def evaluate(similarity: np.ndarray, kinds: list[str]) -> tuple[dict, dict]:
    n = len(kinds)
    percent = to_percent(similarity)
    eye = np.eye(n, dtype=bool)
    same_kind = np.array([[a == b for b in kinds] for a in kinds]) & ~eye
    positive, negative, hard = percent[eye], percent[~eye], percent[same_kind]

    i2t, t2i = rank_of_correct(similarity), rank_of_correct(similarity.T)
    threshold, threshold_acc = best_threshold(positive, negative)
    metrics = {
        "n": n,
        "auc": auc(positive, negative),
        "auc_hard": auc(positive, hard),
        "i2t_r1": float((i2t == 1).mean()), "i2t_r5": float((i2t <= 5).mean()),
        "t2i_r1": float((t2i == 1).mean()), "t2i_r5": float((t2i <= 5).mean()),
        "mrr": float((1.0 / i2t).mean()),
        "pos_mean": float(positive.mean()), "pos_std": float(positive.std()),
        "neg_mean": float(negative.mean()), "neg_std": float(negative.std()),
        "hard_mean": float(hard.mean()) if len(hard) else float("nan"),
        "gap": float(positive.mean() - negative.mean()),
        "threshold": threshold, "threshold_acc": threshold_acc,
        "chance_r1": 1.0 / n,
    }
    groups = {"Matching note": positive, "Other note, same kind": hard,
              "Other note, other kind": percent[~eye & ~same_kind]}
    return metrics, groups


# ---------------------------------------------------------------------------------------------
# Charts

def chart_distributions(plt, per_model: dict, path: Path) -> None:
    """Small multiples: one panel per model, relevance % of the three kinds of pair."""
    lo = min(min(g.min() for g in groups.values() if len(g)) for groups in per_model.values())
    hi = max(max(g.max() for g in groups.values() if len(g)) for groups in per_model.values())
    bins = np.linspace(np.floor(lo), np.ceil(hi), 40)
    fig, axes = plt.subplots(len(per_model), 1, figsize=(8, 2.6 * len(per_model) + 0.8), sharex=True,
                             squeeze=False)
    for ax, (label, groups) in zip(axes[:, 0], per_model.items()):
        for colour, (name, values) in zip(SERIES, groups.items()):
            if len(values):
                weights = np.full(len(values), 100.0 / len(values))  # share of that group, so sizes compare
                ax.hist(values, bins=bins, weights=weights, histtype="stepfilled", color=colour, alpha=0.25)
                ax.hist(values, bins=bins, weights=weights, histtype="step", color=colour, linewidth=2,
                        label=name)
        ax.set_title(label, fontsize=11)
        ax.set_ylabel("% of pairs")
        ax.grid(axis="x", visible=False)
    axes[0, 0].legend(loc="lower left", ncols=3, bbox_to_anchor=(0, 1.2), fontsize=10)
    axes[-1, 0].set_xlabel("Relevance score shown in the app (%)")
    fig.suptitle("Matching notes score higher than other notes", x=0.02, ha="left", fontweight="bold",
                 color=TEXT, y=1.0)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def chart_matrix(plt, similarity: np.ndarray, ids: list[str], label: str, path: Path) -> None:
    from matplotlib.colors import LinearSegmentedColormap

    cmap = LinearSegmentedColormap.from_list("blue", SEQUENTIAL_BLUE)
    percent = to_percent(similarity)
    fig, ax = plt.subplots(figsize=(9.5, 8.5))
    im = ax.imshow(percent, cmap=cmap)
    ax.set_xticks(range(len(ids)), ids, rotation=90, fontsize=7)
    ax.set_yticks(range(len(ids)), ids, fontsize=7)
    ax.set_xlabel("Note")
    ax.set_ylabel("Screenshot")
    ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    bar = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    bar.set_label("Relevance (%)", color=TEXT_2)
    bar.outline.set_visible(False)
    ax.set_title(f"{label}: every screenshot vs every note\n(the diagonal is each screenshot's own note)")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def chart_metrics(plt, metrics: dict[str, dict], path: Path) -> None:
    """Grouped bars: retrieval and AUC per model, with the chance level."""
    names = [("auc", "AUC"), ("auc_hard", "AUC vs same kind"), ("i2t_r1", "Image → note R@1"),
             ("t2i_r1", "Note → image R@1"), ("mrr", "MRR")]
    models = list(metrics)
    x = np.arange(len(names))
    width = 0.8 / len(models)
    fig, ax = plt.subplots(figsize=(9, 4.2))
    for i, (colour, model) in enumerate(zip(SERIES, models)):
        values = [metrics[model][key] for key, _ in names]
        bars = ax.bar(x + (i - (len(models) - 1) / 2) * width, values, width * 0.9, color=colour, label=model,
                      edgecolor="white", linewidth=2)
        ax.bar_label(bars, labels=[f"{v:.3f}" if key.startswith("auc") else f"{v:.2f}"
                                  for v, (key, _) in zip(values, names)], padding=3, fontsize=9, color=TEXT)
    ax.set_xticks(x, [label for _, label in names])
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("Score (1 = perfect)")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", bbox_to_anchor=(0, 1.16), ncols=len(models))
    ax.set_title("Matcher quality by model", pad=34)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--model", action="append", metavar="NAME:BACKEND",
                        help=f"repeatable (default: {' and '.join(DEFAULT_MODELS)})")
    parser.add_argument("--device", choices=["cpu", "cuda"], help="default: the GPU if PyTorch sees one")
    parser.add_argument("--out", type=Path, help="results folder (default: eval/results/matcher-<time>)")
    args = parser.parse_args()

    items = load_dataset(args.dataset)
    kinds, ids = [item.kind for item in items], [item.id for item in items]
    out = results_dir("matcher", args.out)
    print(f"{len(items)} items from {args.dataset}; results in {out}")

    all_metrics, all_groups, matrices = {}, {}, {}
    for spec in args.model or DEFAULT_MODELS:
        name, _, backend = spec.rpartition(":")
        if backend not in ("jina", "clip") or not name:
            raise SystemExit(f"--model {spec!r}: expected NAME:jina or NAME:clip")
        print(f"\n== {name} ({backend})")
        images, texts, timing = embed_all(name, backend, items, args.device)
        similarity = images @ texts.T
        metrics, groups = evaluate(similarity, kinds)
        metrics.update(timing)
        all_metrics[name], all_groups[name], matrices[name] = metrics, groups, similarity
        np.save(out / f"similarity-{name.replace('/', '_')}.npy", similarity)
        print(f"   AUC {metrics['auc']:.3f} (same kind {metrics['auc_hard']:.3f}) · R@1 image→note "
              f"{metrics['i2t_r1']:.2f} · note→image {metrics['t2i_r1']:.2f} · matching {metrics['pos_mean']:.1f}% "
              f"vs other {metrics['neg_mean']:.1f}% · {timing['device']}")

    with open(out / "metrics.json", "w") as file:
        json.dump({"dataset": display_path(args.dataset), "ids": ids, "kinds": kinds, "models": all_metrics}, file, indent=2)
    with open(out / "pairs.csv", "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["model", "screenshot", "note", "same_item", "same_kind", "cosine", "relevance_percent"])
        for name, sim in matrices.items():
            for i in range(len(ids)):
                for j in range(len(ids)):
                    writer.writerow([name, ids[i], ids[j], int(i == j), int(kinds[i] == kinds[j]),
                                     f"{sim[i, j]:.5f}", f"{to_percent(sim[i, j]):.2f}"])

    rows = [[name, f"{m['auc']:.3f}", f"{m['auc_hard']:.3f}", f"{m['i2t_r1']:.2f}", f"{m['i2t_r5']:.2f}",
             f"{m['t2i_r1']:.2f}", f"{m['mrr']:.2f}", f"{m['pos_mean']:.1f} ± {m['pos_std']:.1f}",
             f"{m['neg_mean']:.1f} ± {m['neg_std']:.1f}", f"{m['gap']:.1f}",
             f"{m['threshold']:.1f}% ({m['threshold_acc']:.0%})",
             f"{m['image_ms']:.0f} / {m['text_ms']:.0f} ({m['device']})"]
            for name, m in all_metrics.items()]
    table = markdown_table(["Model", "AUC", "AUC same kind", "Img→note R@1", "R@5", "Note→img R@1", "MRR",
                            "Matching %", "Other %", "Gap (pp)", "Best threshold (acc.)",
                            "Embed ms img / text"], rows)
    summary = (f"# Matcher benchmark\n\nDataset: `{display_path(args.dataset)}`, {len(items)} screenshot/note pairs, "
               f"{len(set(kinds))} kinds. Chance level for R@1: {1 / len(items):.3f}; for AUC: 0.5.\n\n{table}\n")
    (out / "summary.md").write_text(summary, encoding="utf-8")
    print("\n" + table)

    plt = chart_style()
    if plt is None:
        print("\nmatplotlib not installed: no charts (pip install matplotlib).")
        return
    chart_distributions(plt, all_groups, out / "score_distributions.png")
    chart_metrics(plt, all_metrics, out / "metrics.png")
    first = next(iter(matrices))
    chart_matrix(plt, matrices[first], ids, first, out / "similarity_matrix.png")
    print(f"\nCharts and tables in {out}")


if __name__ == "__main__":
    main()
