"""How hard EssentialSpace may push the machine while it turns a capture into a note.

On a single-GPU desktop the GPU also draws the screen, so running the models flat out
makes the whole desktop stutter. Measured on an RX 9060 XT (vision + note for one
2560x1440 screenshot):

    fast      full GPU, full-size screenshot          ~14 s   GPU ~97% throughout
    balanced  full GPU, screenshot <=1280px, batch 64 ~7 s    GPU ~97%, in shorter bursts
    gentle    ~40% of layers on GPU, rest on CPU      ~24 s   GPU ~24%, CPU ~50%
    cpu       no GPU at all                           ~47 s   GPU ~5%,  CPU ~60%

The profile lives in config.toml ([performance] profile = "gentle") and is read by every
process that runs models (the capture, the app's tag backfill).
"""
from dataclasses import dataclass
import os

DEFAULT_PROFILE = "gentle"


@dataclass(frozen=True)
class Profile:
    name: str
    label: str
    description: str
    gpu_fraction: float        # share of each model's layers on the GPU (1 = all, 0 = CPU only)
    num_batch: int | None      # smaller batches = shorter GPU bursts the desktop can slip between
    thread_fraction: float | None  # share of CPU cores for the CPU part; None = Ollama's default
    image_max_side: int        # screenshots are downscaled to this before the vision model
    matcher_on_cpu: bool       # run the image/note matcher (PyTorch) on the CPU
    nice: int                  # lower the capture process's CPU priority (Unix)

    def num_thread(self) -> int | None:
        if self.thread_fraction is None:
            return None
        return max(1, int((os.cpu_count() or 2) * self.thread_fraction))

    def ollama_options(self, model: str) -> dict:
        options: dict = {}
        if self.num_batch:
            options["num_batch"] = self.num_batch
        if (threads := self.num_thread()) is not None:
            options["num_thread"] = threads
        if self.gpu_fraction <= 0:
            options["num_gpu"] = 0
        elif self.gpu_fraction < 1:
            # Never fail towards full load: if the layer count is unknown (model not visible to Ollama
            # yet, server busy), assume a typical size; Ollama caps num_gpu at the real layer count.
            layers = _layer_count(model) or _TYPICAL_LAYERS
            options["num_gpu"] = max(1, round(layers * self.gpu_fraction))
        return options


PROFILES: dict[str, Profile] = {
    profile.name: profile for profile in (
        Profile("gentle", "Gentle", "Keeps the desktop smooth: shares the work between GPU and CPU. Slower.",
                gpu_fraction=0.4, num_batch=64, thread_fraction=0.5, image_max_side=1280,
                matcher_on_cpu=True, nice=10),
        Profile("cpu", "CPU Only", "Leaves the GPU entirely to the desktop. Slowest.",
                gpu_fraction=0.0, num_batch=64, thread_fraction=0.5, image_max_side=1280,
                matcher_on_cpu=True, nice=10),
        Profile("balanced", "Balanced", "Uses the whole GPU in short bursts. Fast, may stutter briefly.",
                gpu_fraction=1.0, num_batch=64, thread_fraction=None, image_max_side=1280,
                matcher_on_cpu=False, nice=5),
        Profile("fast", "Fast", "Uses the GPU flat out. Fastest; the desktop can stutter.",
                gpu_fraction=1.0, num_batch=None, thread_fraction=None, image_max_side=1920,
                matcher_on_cpu=False, nice=0),
    )
}


def profile(name: str | None) -> Profile:
    return PROFILES.get(name or DEFAULT_PROFILE, PROFILES[DEFAULT_PROFILE])


_TYPICAL_LAYERS = 32
_layer_counts: dict[str, int] = {}


def _layer_count(model: str) -> int | None:
    """Transformer blocks in an Ollama model (e.g. qwen3.block_count = 36), to place a share on the GPU.

    Only successful lookups are remembered, so a failure (model not pulled yet) is retried next time.
    """
    if model in _layer_counts:
        return _layer_counts[model]
    try:
        import ollama
        info = ollama.show(model).modelinfo or {}
    except Exception:
        return None
    count = next((int(value) for key, value in info.items() if key.endswith(".block_count")), None)
    if count:
        _layer_counts[model] = count
    return count


def lower_priority(chosen: Profile) -> None:
    """Make this process yield CPU to the desktop (Ollama runs as its own service, so only ours)."""
    if chosen.nice and hasattr(os, "nice"):
        try:
            os.nice(chosen.nice)
        except OSError:
            pass
