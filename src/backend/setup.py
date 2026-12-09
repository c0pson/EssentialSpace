from backend.agents.models import Models, Model, SOURCE
from backend.config import ConfigParser

from collections.abc import Callable
from enum import StrEnum

from huggingface_hub import snapshot_download
import ollama
import shutil
import subprocess
import platform
import glob
import json
import sys
import os
import re

from subprocess import CalledProcessError, TimeoutExpired, SubprocessError
from json import JSONDecodeError


class ConfigurationDetector:
    def __init__(self):
        self.cpu_info = self.get_cpu_info()
        self.gpu_info = self.get_gpu_info()
        self.ram_info = self.get_ram_info()

    def get_config(self):
        return {"CPU": self.cpu_info, "GPU": self.gpu_info, "RAM": self.ram_info}

    def get_cpu_info(self):
        logical_cores = os.cpu_count()
        physical_cores = None
        speed_mhz = None
        try:
            result = subprocess.run(["lscpu", "-J"], capture_output=True, text=True, timeout=5, check=True)
            fields = {item["field"].rstrip(":").lower(): item["data"] for item in json.loads(result.stdout).get("lscpu", [])}
            physical_cores = int(fields["core(s) per socket"]) * int(fields["socket(s)"])
            frequency = fields.get("cpu max mhz") or fields.get("cpu mhz")
            if frequency:
                speed_mhz = float(frequency)
        except (OSError, SubprocessError, ValueError, KeyError, JSONDecodeError):
            pass
        if speed_mhz is None:
            try:
                with open("/proc/cpuinfo", encoding="utf-8") as cpuinfo:
                    speeds = [float(match.group(1)) for line in cpuinfo if (match := re.match(r"\s*cpu MHz\s*:\s*([\d.]+)", line))]
                if speeds:
                    speed_mhz = max(speeds)
            except OSError:
                pass
        return {
            "processor": platform.processor() or platform.machine(),
            "speed_mhz": speed_mhz,
            "physical_cores": physical_cores,
            "logical_cores": logical_cores,
        }

    def get_gpu_info(self):
        devices = []
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,compute_cap,driver_version", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            for line in result.stdout.splitlines():
                name, memory, compute_capability, driver = [part.strip() for part in line.split(",", 3)]
                devices.append({
                    "vendor": "NVIDIA",
                    "name": name,
                    "vram_mb": int(float(memory)),
                    "compute_capability": compute_capability,
                    "driver_version": driver,
                })
        except (OSError, SubprocessError, ValueError):
            pass
        if not devices:
            try:
                result = subprocess.run(
                    ["rocm-smi", "--showproductname", "--showmeminfo", "vram", "--json"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=True,
                )
                report = json.loads(result.stdout)
                for gpu, details in report.items():
                    if not isinstance(details, dict):
                        continue
                    normalized = {key.lower(): value for key, value in details.items()}
                    name = next((value for key, value in normalized.items() if "product name" in key), gpu)
                    total = next((value for key, value in normalized.items() if "vram total" in key), None)
                    vram_mb = int(total) // (1024 * 1024) if total and str(total).isdigit() else None
                    devices.append({"vendor": "AMD", "name": name, "vram_mb": vram_mb, "rocm": True})
            except (OSError, SubprocessError, ValueError, JSONDecodeError):
                pass
        if not devices:
            for path in glob.glob("/sys/class/drm/card[0-9]*/device"):
                try:
                    with open(os.path.join(path, "vendor"), encoding="utf-8") as file:
                        if file.read().strip().lower() != "0x1002":
                            continue
                    with open(os.path.join(path, "mem_info_vram_total"), encoding="utf-8") as file:
                        vram_mb = int(file.read().strip()) // (1024 * 1024)
                    name = "AMD GPU"
                    try:
                        with open(os.path.join(path, "product_name"), encoding="utf-8") as file:
                            name = file.read().strip() or name
                    except OSError:
                        pass
                    devices.append({"vendor": "AMD", "name": name, "vram_mb": vram_mb, "rocm": True})
                except (OSError, ValueError):
                    continue
        return devices

    def get_ram_info(self):
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            total_bytes = pages * page_size
        except (AttributeError, OSError, ValueError):
            total_bytes = None
        if total_bytes is None:
            try:
                with open("/proc/meminfo", encoding="utf-8") as meminfo:
                    match = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo.read(), re.MULTILINE)
                total_bytes = int(match.group(1)) * 1024 if match else None
            except OSError:
                pass
        return {
            "total_bytes": total_bytes,
            "total_gb": round(total_bytes / (1024 ** 3), 2) if total_bytes is not None else None,
        }


class OllamaState(StrEnum):
    READY = "ready"
    NOT_INSTALLED = "not_installed"
    NOT_RUNNING = "not_running"


def ollama_state() -> OllamaState:
    try:
        ollama.list()
        return OllamaState.READY
    except Exception:  # httpx ConnectError and friends
        return OllamaState.NOT_RUNNING if shutil.which("ollama") else OllamaState.NOT_INSTALLED


def ollama_install_commands() -> list[tuple[str, str]]:
    """(what it does, terminal command) to install and start Ollama on this platform."""
    if sys.platform == "win32":
        return [("Install Ollama", "winget install Ollama.Ollama"),
                ("Start it (or open the Ollama app)", "ollama serve")]
    if sys.platform == "darwin":
        return [("Install Ollama", "brew install ollama"),
                ("Start it (or open the Ollama app)", "ollama serve")]
    return [("Install Ollama", "curl -fsSL https://ollama.com/install.sh | sh"),
            ("Start it", "systemctl start ollama")]


OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"


def ollama_version() -> str | None:
    """The running Ollama server's version, e.g. "0.24.0" (None if unreachable)."""
    import json
    import os
    import urllib.request
    host = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    host = host if host.startswith("http") else f"http://{host}"
    try:
        with urllib.request.urlopen(f"{host.rstrip('/')}/api/version", timeout=3) as response:
            return json.load(response).get("version")
    except Exception:
        return None


def model_url(model: Model) -> str:
    match model.source:
        case SOURCE.OLLAMA: return f"https://ollama.com/library/{model.name}"
        case SOURCE.HUGGING_FACE: return f"https://huggingface.co/{model.name}"
    return ""


Reporter = Callable[[str, str], None]


def _print_reporter(message: str, detail: str) -> None:
    print(f"\r{message} {detail}".ljust(80), end="" if detail else "\n", flush=True)


class ModelSetup:
    def __init__(self, models: Models, report: Reporter = _print_reporter):
        self.models = models
        self.report = report

    def run(self) -> None:
        """Download whatever is missing; raises RuntimeError with a readable message on failure."""
        self.report("Checking models…", "")
        for model in self.models:
            if self.is_available(model):
                continue
            if not self.pull_model(model):
                raise RuntimeError(f"Could not download {model.name} ({model.source}).")
        self.report("All models are ready.", "")

    def missing(self) -> list[Model]:
        return [model for model in self.models if not self.is_available(model)]

    def is_available(self, model: Model) -> bool:
        match model.source:
            case SOURCE.OLLAMA:
                if ollama_state() is not OllamaState.READY:
                    return False
                try:
                    ollama.show(model.name)
                    return True
                except ollama.ResponseError:
                    return False
            case SOURCE.HUGGING_FACE:
                try:
                    snapshot_download(model.name, local_files_only=True)
                    return True
                except Exception:
                    return False
        return False

    def pull_model(self, model: Model) -> bool:
        match model.source:
            case SOURCE.OLLAMA: return self.ensure_ollama_model(model.name)
            case SOURCE.HUGGING_FACE: return self.ensure_hf_model(model.name)
        return False

    @staticmethod
    def ensure_ollama_running() -> None:
        state = ollama_state()
        if state is OllamaState.NOT_INSTALLED:
            raise RuntimeError(f"Ollama is not installed. Install it from {OLLAMA_DOWNLOAD_URL}.")
        if state is OllamaState.NOT_RUNNING:
            raise RuntimeError("Ollama is installed but not running. Start it with `ollama serve`.")

    def ensure_ollama_model(self, name: str) -> bool:
        self.ensure_ollama_running()
        message = f"Downloading {name}…"
        self.report(message, "")
        try:
            for progress in ollama.pull(name, stream=True):
                if progress.total and progress.completed:
                    self.report(message, f"{progress.completed / 1e9:.1f} of {progress.total / 1e9:.1f} GB")
            return True
        except ollama.ResponseError as error:
            # Pass Ollama's own reason on (e.g. "requires a newer version of Ollama"), not just "failed".
            reason = " ".join(error.error.split())
            if "newer version" in reason:
                version = ollama_version()
                raise RuntimeError(
                    f"{name} needs a newer Ollama than the one running"
                    f"{f' ({version})' if version else ''}. Update Ollama from {OLLAMA_DOWNLOAD_URL}, "
                    "or start the newer Ollama you already have."
                ) from error
            raise RuntimeError(f"Ollama couldn't download {name}: {reason}") from error

    def ensure_hf_model(self, repo_id: str) -> bool:
        self.report(f"Downloading {repo_id}…", "This one takes a while")
        try:
            snapshot_download(repo_id)
            return True
        except Exception as error:
            self.report(f"Failed to download {repo_id}", str(error))
            return False


def configured_models(config_parser: ConfigParser | None = None) -> Models:
    return Models.from_config((config_parser or ConfigParser()).get_models())


def ensure_models(config_parser: ConfigParser | None = None) -> None:
    ModelSetup(configured_models(config_parser)).run()


def main():
    ensure_models()


if __name__ == "__main__":
    main()
