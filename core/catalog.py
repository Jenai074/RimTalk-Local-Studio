# -*- coding: utf-8 -*-
"""
catalog.py —— 按硬件档位推荐的引擎与模型目录、本地模型扫描、以及带断点续传的后台下载器。
"""

import os
import shutil
import threading
import time
import urllib.request
from pathlib import Path

from .config import MODELS_DIR, PROJECT_DIR, RUNTIME_DIR

# 引擎目录（默认内嵌 CUDA 13，同时提供老驱动 CUDA 12 与纯开源 Vulkan/CPU 备选）
ENGINE_CATALOG = [
    {
        "id": "strata-cuda13",
        "name": "Strata 推理引擎（内嵌默认 · CUDA 13）",
        "kind": "strata",
        "cuda_req": 13,
        "bundled_rel": "runtime/strata-cuda13",
        "desc": "针对 Qwen4 MoE 深度优化，支持 MTP 投机解码与 Expert Arena 零读盘，8G 显存也能跑 50–60 tok/s。",
        "download_url": "https://github.com/strata-ai/strata/releases",
        "auto_detect_note": "优先使用整合包内置的 runtime/strata-cuda13，若为空则自动检测本机已安装的 Strata。",
    },
    {
        "id": "llama-cpp-cuda13",
        "name": "llama.cpp Server（开源通用 · CUDA 13）",
        "kind": "llama_cpp",
        "cuda_req": 13,
        "bundled_rel": "runtime/llama-cuda13",
        "desc": "全开源通用 GGUF 引擎，适合 4B/8B 轻量模型或直接免打包运行各类 GGUF 权重。",
        "download_url": "https://github.com/ggml-org/llama.cpp/releases",
        "auto_detect_note": "放入 runtime/llama-cuda13/llama-server.exe 即可直接托管。",
    },
    {
        "id": "llama-cpp-cuda12",
        "name": "llama.cpp Server（老驱动兼容 · CUDA 12.4）",
        "kind": "llama_cpp",
        "cuda_req": 12,
        "bundled_rel": "runtime/llama-cuda12",
        "desc": "显卡驱动不支持 CUDA 13 时的零门槛替代引擎，几乎兼容近三年全部 NVIDIA 驱动。",
        "download_url": "https://github.com/ggml-org/llama.cpp/releases",
        "auto_detect_note": "放入 runtime/llama-cuda12/llama-server.exe 即可自动接管。",
    },
    {
        "id": "llama-cpp-vulkan",
        "name": "llama.cpp Server（AMD / 核显通用 · Vulkan）",
        "kind": "llama_cpp",
        "cuda_req": 0,
        "bundled_rel": "runtime/llama-vulkan",
        "desc": "不依赖 NVIDIA CUDA，支持 AMD 独显与集成显卡加速。",
        "download_url": "https://github.com/ggml-org/llama.cpp/releases",
        "auto_detect_note": "放入 runtime/llama-vulkan/llama-server.exe 即可运行。",
    },
]

# 按硬件档位给出“唯一主推”模型目录（支持 HF-Mirror 国内高速直连与官方源切换）
MODEL_CATALOG = [
    {
        "id": "qwen4-35b-gsq-q3k",
        "name": "Qwen4-35B-A3B · GSQ-RCO-Q3_K（黄金平衡主推）",
        "tiers": ["mid_8g", "high_12g"],
        "recommended_engine": "strata-cuda13",
        "size_gb": 15.5,
        "vram_min_gb": 8,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-GSQ-RCO-Q3_K.gguf",
        "hf_repo": "ISTA-DASLab/Qwen4-35B-A3B-GGUF",
        "hf_file": "Qwen4-35B-A3B-GSQ-RCO-Q3_K.gguf",
        "tags": ["35B MoE", "99.8%精度", "Strata原生加速", "8G显存+32G内存"],
        "summary": "15.5GB 体积内综合智商与 JSONL 稳定性最强，配合 Strata 留 3G 显存给环世界，对话又快又有梗。",
    },
    {
        "id": "qwen4-35b-iq4xs",
        "name": "Qwen4-35B-A3B · Unsloth UD-IQ4_XS（高精旗舰）",
        "tiers": ["ultra_24g", "high_12g"],
        "recommended_engine": "strata-cuda13",
        "size_gb": 19.1,
        "vram_min_gb": 12,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
        "hf_repo": "unsloth/Qwen4-35B-A3B-GGUF",
        "hf_file": "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
        "tags": ["35B MoE", "高精度", "12G–24G+显存"],
        "summary": "Unsloth 动态 4-bit 量化，角色长期人设记忆与复杂剧情理解拉满，适合大显存玩家。",
    },
    {
        "id": "qwen3-8b-q4km",
        "name": "Qwen3-8B · Q4_K_M（6G显存 / 16G内存主力）",
        "tiers": ["low_6g"],
        "recommended_engine": "llama-cpp-cuda13",
        "size_gb": 5.0,
        "vram_min_gb": 6,
        "ram_min_gb": 16,
        "filename": "Qwen3-8B-Q4_K_M.gguf",
        "hf_repo": "Qwen/Qwen3-8B-GGUF",
        "hf_file": "Qwen3-8B-Q4_K_M.gguf",
        "tags": ["8B 稠密", "仅 5.0GB", "16G内存无压力"],
        "summary": "体积小巧、中文对话自然，不会和环世界抢内存，6G–8G 显存 + 16G 内存笔记本的首选。",
    },
    {
        "id": "qwen3-4b-q4km",
        "name": "Qwen3-4B · Q4_K_M（核显 / 入门轻量版）",
        "tiers": ["cpu_lite"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 2.5,
        "vram_min_gb": 4,
        "ram_min_gb": 16,
        "filename": "Qwen3-4B-Q4_K_M.gguf",
        "hf_repo": "Qwen/Qwen3-4B-GGUF",
        "hf_file": "Qwen3-4B-Q4_K_M.gguf",
        "tags": ["4B 超轻", "仅 2.5GB", "核显/老机可用"],
        "summary": "超低硬件门槛，没有高端独显也能流畅体验殖民者日常斗嘴。",
    },
]


def build_download_url(item: dict, mirror: str = "hf-mirror") -> str:
    host = "https://hf-mirror.com" if mirror == "hf-mirror" else "https://huggingface.co"
    return f"{host}/{item['hf_repo']}/resolve/main/{item['hf_file']}?download=true"


def detect_strata_installation() -> dict:
    """探测内嵌或本机已安装的 Strata 控制端路径。"""
    # 1. 优先检查项目内嵌目录 runtime/strata-cuda13
    embedded = RUNTIME_DIR / "strata-cuda13"
    if embedded.is_dir():
        py = embedded / "python" / "python.exe"
        srv = embedded / "serve" / "server.py"
        if py.is_file() and srv.is_file():
            return {
                "found": True,
                "source": "embedded",
                "label": "内置 CUDA 13 引擎",
                "python": str(py),
                "server": str(srv),
                "cwd": str(embedded),
                "components_dir": str(embedded / "components") if (embedded / "components").is_dir() else str(embedded),
            }

    # 2. 自动检测本机 %LOCALAPPDATA%\Strata\components\control\<latest>
    local_app = os.environ.get("LOCALAPPDATA") or ""
    if local_app:
        ctrl_root = Path(local_app) / "Strata" / "components" / "control"
        if ctrl_root.is_dir():
            versions = sorted([p for p in ctrl_root.iterdir() if p.is_dir()], reverse=True)
            for v in versions:
                py = v / "python" / "python.exe"
                srv = v / "serve" / "server.py"
                if py.is_file() and srv.is_file():
                    return {
                        "found": True,
                        "source": "system",
                        "label": f"本机 Strata {v.name}（CUDA 13）",
                        "python": str(py),
                        "server": str(srv),
                        "cwd": str(v),
                        "components_dir": str(Path(local_app) / "Strata" / "components"),
                    }

    return {"found": False, "source": "none", "label": "未检测到 Strata 引擎"}


def detect_llama_cpp_installation() -> dict:
    """探测内嵌或 PATH 中的 llama-server.exe。"""
    candidates = [
        ("embedded-cuda13", "内置 llama.cpp (CUDA 13)", RUNTIME_DIR / "llama-cuda13" / "llama-server.exe"),
        ("embedded-cuda12", "内置 llama.cpp (CUDA 12)", RUNTIME_DIR / "llama-cuda12" / "llama-server.exe"),
        ("embedded-vulkan", "内置 llama.cpp (Vulkan)", RUNTIME_DIR / "llama-vulkan" / "llama-server.exe"),
        ("embedded-root", "内置 llama.cpp", RUNTIME_DIR / "llama-server.exe"),
    ]
    for src, label, path in candidates:
        if path.is_file():
            return {"found": True, "source": src, "label": label, "exe": str(path)}
    found_path = shutil.which("llama-server")
    if found_path:
        return {"found": True, "source": "path", "label": "系统 PATH llama-server", "exe": found_path}
    return {"found": False, "source": "none", "label": "未检测到 llama.cpp"}


def scan_local_models() -> list:
    """扫描项目 models/ 下的 .gguf，同时自动识别本机已配置好的 Strata 游戏 NPC 预设（如有）。"""
    items = []
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    for p in sorted(MODELS_DIR.glob("*.gguf")):
        try:
            size_gb = round(p.stat().st_size / (1024 ** 3), 2)
        except Exception:
            size_gb = 0.0
        items.append({
            "id": f"gguf:{p.name}",
            "name": p.name,
            "kind": "gguf",
            "path": str(p),
            "size_gb": size_gb,
            "engine_hint": "llama_cpp",
            "badge": "本地 GGUF",
        })

    # 检测项目内或本机已有的 Strata 游戏预设 json
    preset_candidates = list(MODELS_DIR.glob("*.json"))
    known_local_preset = Path(r"E:\Strata\Strata-data\qwen4-apex-npc\strata-qwen4-apex-npc.json")
    if known_local_preset.is_file():
        preset_candidates.append(known_local_preset)

    seen = set()
    for jp in preset_candidates:
        key = str(jp.resolve())
        if key in seen:
            continue
        seen.add(key)
        items.append({
            "id": f"strata_cfg:{jp.name}",
            "name": f"{jp.stem}（Strata 调优预设）",
            "kind": "strata_config",
            "path": str(jp),
            "size_gb": 14.4 if "apex" in jp.name.lower() else 0.0,
            "engine_hint": "strata",
            "badge": "Strata 预设",
        })

    return items


def get_recommended_bundle(tier: str, gpu: dict, mirror: str = "hf-mirror") -> dict:
    """按硬件档位与 CUDA 驱动上限给出“唯一主推”引擎与模型组合。"""
    # 选择主推模型
    model = None
    for m in MODEL_CATALOG:
        if tier in m["tiers"]:
            model = dict(m)
            break
    if model is None:
        model = dict(MODEL_CATALOG[-1])
    model["download_url"] = build_download_url(model, mirror)
    model["installed"] = (MODELS_DIR / model["filename"]).is_file()

    # 选择主推引擎
    if not gpu.get("available"):
        eng_id = "llama-cpp-vulkan"
    elif tier in ("mid_8g", "high_12g", "ultra_24g") and gpu.get("cuda13_ready", True):
        eng_id = "strata-cuda13"
    elif gpu.get("cuda13_ready", True):
        eng_id = "llama-cpp-cuda13"
    elif gpu.get("cuda12_ready", False):
        eng_id = "llama-cpp-cuda12"
    else:
        eng_id = "llama-cpp-vulkan"

    engine = next((dict(e) for e in ENGINE_CATALOG if e["id"] == eng_id), dict(ENGINE_CATALOG[0]))
    strata_info = detect_strata_installation()
    llama_info = detect_llama_cpp_installation()

    if engine["kind"] == "strata":
        engine["installed"] = strata_info["found"]
        engine["status_text"] = strata_info["label"]
    else:
        engine["installed"] = llama_info["found"]
        engine["status_text"] = llama_info["label"]

    return {
        "tier": tier,
        "engine": engine,
        "model": model,
        "strata_detected": strata_info,
        "llama_detected": llama_info,
        "all_models": [
            dict(
                m,
                download_url=build_download_url(m, mirror),
                installed=(MODELS_DIR / m["filename"]).is_file(),
                is_recommended=(m["id"] == model["id"]),
            )
            for m in MODEL_CATALOG
        ],
        "all_engines": ENGINE_CATALOG,
        "local_models": scan_local_models(),
    }


class DownloadManager:
    """支持断点续传（HTTP Range）的模型后台下载管理器。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._tasks = {}
        self._cancel_flags = {}

    def status(self) -> list:
        with self._lock:
            return [dict(v) for v in self._tasks.values()]

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            if task_id in self._cancel_flags:
                self._cancel_flags[task_id].set()
                return True
        return False

    def start_model_download(self, model_id: str, mirror: str = "hf-mirror") -> tuple:
        item = next((m for m in MODEL_CATALOG if m["id"] == model_id), None)
        if not item:
            return False, "未找到对应的推荐模型"
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        dest = MODELS_DIR / item["filename"]
        if dest.is_file():
            return True, f"模型已存在：{dest.name}"

        with self._lock:
            cur = self._tasks.get(model_id)
            if cur and cur.get("state") == "downloading":
                return True, "该模型正在下载中"
            cancel_ev = threading.Event()
            self._cancel_flags[model_id] = cancel_ev
            self._tasks[model_id] = {
                "id": model_id,
                "name": item["name"],
                "filename": item["filename"],
                "url": build_download_url(item, mirror),
                "state": "downloading",
                "downloaded_bytes": 0,
                "total_bytes": int(item["size_gb"] * (1024 ** 3)),
                "speed_mb_s": 0.0,
                "percent": 0.0,
                "message": "正在连接下载镜像...",
            }

        t = threading.Thread(
            target=self._worker,
            args=(model_id, item, mirror, dest, cancel_ev),
            daemon=True,
        )
        t.start()
        return True, "已开始后台下载"

    def _worker(self, task_id: str, item: dict, mirror: str, dest: Path, cancel_ev: threading.Event):
        part = dest.with_suffix(dest.suffix + ".part")
        url = build_download_url(item, mirror)
        existing = part.stat().st_size if part.is_file() else 0

        try:
            headers = {"User-Agent": "RimTalk-Local-Studio/1.0"}
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                status = getattr(resp, "status", 200)
                if status == 200 and existing > 0:
                    existing = 0
                    mode = "wb"
                else:
                    mode = "ab" if existing > 0 else "wb"
                cl = resp.headers.get("Content-Length")
                total = (existing + int(cl)) if (cl and cl.isdigit()) else int(item["size_gb"] * (1024 ** 3))

                done = existing
                t_last = time.perf_counter()
                b_last = done
                with open(part, mode) as fp:
                    while True:
                        if cancel_ev.is_set():
                            with self._lock:
                                self._tasks[task_id]["state"] = "cancelled"
                                self._tasks[task_id]["message"] = "已暂停（保留断点，可随时继续）"
                            return
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fp.write(chunk)
                        done += len(chunk)
                        now = time.perf_counter()
                        if now - t_last >= 0.4:
                            speed = (done - b_last) / max(0.01, now - t_last) / (1024 * 1024)
                            pct = round(min(99.9, done * 100.0 / max(1, total)), 1)
                            with self._lock:
                                t_info = self._tasks[task_id]
                                t_info["downloaded_bytes"] = done
                                t_info["total_bytes"] = total
                                t_info["speed_mb_s"] = round(speed, 1)
                                t_info["percent"] = pct
                                t_info["message"] = f"下载中 {done / (1024**3):.2f} / {total / (1024**3):.2f} GB"
                            t_last = now
                            b_last = done

            part.replace(dest)
            with self._lock:
                t_info = self._tasks[task_id]
                t_info["state"] = "done"
                t_info["percent"] = 100.0
                t_info["speed_mb_s"] = 0.0
                t_info["message"] = "下载完成，已就绪"
        except Exception as exc:
            with self._lock:
                t_info = self._tasks[task_id]
                t_info["state"] = "error"
                t_info["speed_mb_s"] = 0.0
                t_info["message"] = f"下载中断：{exc}（支持断点续传，可点击重试）"
