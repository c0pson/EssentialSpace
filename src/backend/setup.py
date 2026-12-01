from backend.agents.models import Models, Model, SOURCE

from huggingface_hub import snapshot_download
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


class ModelSetup:
    def __init__(self, models: Models):
        self.setup_all_models(models)

    def setup_all_models(self, models: Models):
        for model in models:
            if not self.pull_model(model):
                raise RuntimeError("Could not find and/or pull the {model}.")

    def pull_model(self, model: Model) -> bool:
        match model.source:
            case SOURCE.OLLAMA: return self.ensure_ollama_model(model.name)
            case SOURCE.HUGGING_FACE: return self.ensure_pip(model.name)

    def ensure_ollama_model(self, name: str) -> bool:
        if subprocess.run(["ollama", "show", name], capture_output=True).returncode == 0:
            return True
        try:
            subprocess.run(["ollama", "pull", name], check=True, timeout=3600)
            return True
        except (CalledProcessError, TimeoutExpired, FileNotFoundError):
            return False

    def ensure_pip(self, *packages: str) -> bool:
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", *packages], check=True)
            return True
        except (CalledProcessError, TimeoutExpired):
            return False

    def ensure_hf_model(self, repo_id: str) -> bool:
        if not self.ensure_pip("huggingface_hub"):
            return False
        try:
            snapshot_download(repo_id)
            return True
        except Exception:
            return False
