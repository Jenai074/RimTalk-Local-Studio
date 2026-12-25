# -*- coding: utf-8 -*-
"""
catalog.py —— 按硬件档位推荐的引擎与模型目录（含标准版与可选去审查版）、
内嵌 CUDA 13 引擎识别、本地模型扫描，以及带断点续传的后台下载器。
"""

import os
import shutil
import threading
import time
import urllib.request
from pathlib import Path

from .config import MODELS_DIR, RUNTIME_DIR

# 引擎目录（默认内嵌绿色 CUDA 13 + Python 运行环境）
ENGINE_CATALOG = [
    {
        "id": "strata-cuda13",
        "name": "Strata 推理引擎（已内置 · CUDA 13）",
        "kind": "strata",
        "cuda_req": 13,
        "bundled_rel": "runtime/strata-cuda13",
        "desc": "已随本整合包完整内嵌（含 Python 运行环境 + Qwen4 极速内核 + 通用内核），解压即用无需安装。",
        "download_url": "https://github.com/strata-ai/strata/releases",
        "install_steps": [
            "本引擎已内置在 runtime/strata-cuda13 目录，无需手动安装。",
            "请确认 NVIDIA 显卡驱动支持 CUDA 13（本软件首页会自动体检提示）。",
        ],
    },
    {
        "id": "llama-cpp-cuda13",
        "name": "llama.cpp Server（开源通用 · CUDA 13）",
        "kind": "llama_cpp",
        "cuda_req": 13,
        "bundled_rel": "runtime/llama-cuda13",
        "desc": "开源通用 GGUF 引擎，可直接加载任意 .gguf 文件（适合 4B/8B 轻量模型）。",
        "download_url": "https://github.com/ggml-org/llama.cpp/releases",
        "install_steps": [
            "点击右侧“官方发布页”下载带 win-cuda-13 字样的 zip 压缩包。",
            "解压后将其中的 llama-server.exe 与同目录 .dll 放入 runtime/llama-cuda13/ 文件夹。",
            "回到本页刷新即可自动识别。",
        ],
    },
    {
        "id": "llama-cpp-cuda12",
        "name": "llama.cpp Server（老驱动兼容 · CUDA 12.4）",
        "kind": "llama_cpp",
        "cuda_req": 12,
        "bundled_rel": "runtime/llama-cuda12",
        "desc": "当显卡驱动不支持 CUDA 13 且暂不方便更新驱动时的替代方案。",
        "download_url": "https://github.com/ggml-org/llama.cpp/releases",
        "install_steps": [
            "下载带 win-cuda-12.4 字样的 zip 压缩包。",
            "解压放入 runtime/llama-cuda12/ 文件夹（需包含 llama-server.exe）。",
            "回到本页刷新即可自动接管。",
        ],
    },
    {
        "id": "llama-cpp-vulkan",
        "name": "llama.cpp Server（AMD / 核显通用 · Vulkan）",
        "kind": "llama_cpp",
        "cuda_req": 0,
        "bundled_rel": "runtime/llama-vulkan",
        "desc": "不依赖 NVIDIA 显卡，支持 AMD 独显与核显加速。",
        "download_url": "https://github.com/ggml-org/llama.cpp/releases",
        "install_steps": [
            "下载带 win-vulkan 字样的 zip 压缩包。",
            "解压放入 runtime/llama-vulkan/ 文件夹（需包含 llama-server.exe）。",
            "回到本页刷新即可自动识别。",
        ],
    },
]

# 模型目录：同时提供「标准官方版」与「可选去审查版（角色扮演推荐）」
MODEL_CATALOG = [
    {
        "id": "qwen4-35b-gsq-q3k",
        "name": "Qwen4-35B-A3B · GSQ-RCO-Q3_K",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["mid_8g", "high_12g"],
        "recommended_engine": "strata-cuda13",
        "size_gb": 15.5,
        "vram_min_gb": 8,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-GSQ-RCO-Q3_K.gguf",
        "hf_repo": "ISTA-DASLab/Qwen4-35B-A3B-GGUF",
        "hf_file": "Qwen4-35B-A3B-GSQ-RCO-Q3_K.gguf",
        "tags": ["35B MoE", "标准版", "99.8%精度", "8G显存+32G内存"],
        "summary": "15.5GB 体积内综合智商与 JSONL 稳定性最强，配合内置 Strata 引擎给环世界留足 3GB 显存。",
    },
    {
        "id": "qwen4-35b-apex-abliterated",
        "name": "Qwen4-35B-A3B · VAL-APEX-MiniPlus-V3（去审查）",
        "edition": "uncensored",
        "edition_label": "可选去审查",
        "tiers": ["mid_8g", "high_12g", "ultra_24g"],
        "recommended_engine": "strata-cuda13",
        "size_gb": 14.4,
        "vram_min_gb": 8,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-VAL-APEX-MiniPlus-V3-Abliterated-00001-of-00002.gguf",
        "hf_repo": "HauhauCS/Qwen4-35B-A3B-Uncensored-HauhauCS-Aggressive",
        "hf_file": "Qwen4-35B-A3B-Uncensored-HauhauCS-Aggressive-IQ3_M.gguf",
        "tags": ["35B MoE", "去审查角色扮演", "极速 58 tok/s", "8G显存+32G内存"],
        "summary": "专为边缘世界殖民地黑话、战斗与自由角色扮演打造，拒绝说教，对话更放得开且速度极快。",
    },
    {
        "id": "qwen4-35b-iq4xs",
        "name": "Qwen4-35B-A3B · Unsloth UD-IQ4_XS",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["ultra_24g"],
        "recommended_engine": "strata-cuda13",
        "size_gb": 19.1,
        "vram_min_gb": 12,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
        "hf_repo": "unsloth/Qwen4-35B-A3B-GGUF",
        "hf_file": "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
        "tags": ["35B MoE", "标准高精度", "12G–24G+显存"],
        "summary": "动态 4-bit 高精度量化，适合大显存玩家，长期人设记忆与剧情连贯性拉满。",
    },
    {
        "id": "qwen3-8b-q4km",
        "name": "Qwen3-8B · Q4_K_M",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["low_6g"],
        "recommended_engine": "llama-cpp-cuda13",
        "size_gb": 5.0,
        "vram_min_gb": 6,
        "ram_min_gb": 16,
        "filename": "Qwen3-8B-Q4_K_M.gguf",
        "hf_repo": "Qwen/Qwen3-8B-GGUF",
        "hf_file": "Qwen3-8B-Q4_K_M.gguf",
        "tags": ["8B 稠密", "标准版", "仅 5.0GB", "16G内存无压力"],
        "summary": "6G–8G 显存或 16G 内存笔记本首选，体积小不和环世界抢内存，中文聊天自然。",
    },
    {
        "id": "qwen3-8b-abliterated",
        "name": "Qwen3-8B · Abliterated Q4_K_M（去审查）",
        "edition": "uncensored",
        "edition_label": "可选去审查",
        "tiers": ["low_6g"],
        "recommended_engine": "llama-cpp-cuda13",
        "size_gb": 5.0,
        "vram_min_gb": 6,
        "ram_min_gb": 16,
        "filename": "Qwen3-8B-abliterated-Q4_K_M.gguf",
        "hf_repo": "mlabonne/Qwen3-8B-abliterated-GGUF",
        "hf_file": "qwen3-8b-abliterated.Q4_K_M.gguf",
        "tags": ["8B 稠密", "去审查角色扮演", "仅 5.0GB", "16G内存无压力"],
        "summary": "轻量级去审查模型，低配电脑也能体验毫无束缚的边缘世界殖民者斗嘴。",
    },
    {
        "id": "qwen3-4b-q4km",
        "name": "Qwen3-4B · Q4_K_M",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["cpu_lite"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 2.5,
        "vram_min_gb": 4,
        "ram_min_gb": 16,
        "filename": "Qwen3-4B-Q4_K_M.gguf",
        "hf_repo": "Qwen/Qwen3-4B-GGUF",
        "hf_file": "Qwen3-4B-Q4_K_M.gguf",
        "tags": ["4B 超轻", "仅 2.5GB", "核显/老机可用"],
        "summary": "超低硬件门槛，没有高端独显也能流畅体验殖民者日常聊天。",
    },
]


def build_download_url(item: dict, mirror: str = "hf-mirror") -> str:
    host = "https://hf-mirror.com" if mirror == "hf-mirror" else "https://huggingface.co"
    return f"{host}/{item['hf_repo']}/resolve/main/{item['hf_file']}?download=true"


def detect_strata_installation() -> dict:
    """探测内嵌绿色 Strata CUDA 13 引擎（优先）或本机已安装的 Strata。"""
    # 1. 优先检查内嵌标准组件目录 runtime/strata-cuda13/control/<ver>/
    embedded_root = RUNTIME_DIR / "strata-cuda13"
    ctrl_dir = embedded_root / "control"
    if ctrl_dir.is_dir():
        versions = sorted([p for p in ctrl_dir.iterdir() if p.is_dir()], reverse=True)
        for v in versions:
            py = v / "python" / "python.exe"
            srv = v / "serve" / "server.py"
            if py.is_file() and srv.is_file():
                return {
                    "found": True,
                    "source": "embedded",
                    "label": f"已内置绿色 Strata {v.name}（CUDA 13 + Python）",
                    "python": str(py),
                    "server": str(srv),
                    "cwd": str(v),
                    "components_dir": str(embedded_root),
                }

    # 2. 兼容扁平放法 runtime/strata-cuda13/python/python.exe
    if embedded_root.is_dir():
        py = embedded_root / "python" / "python.exe"
        srv = embedded_root / "serve" / "server.py"
        if py.is_file() and srv.is_file():
            return {
                "found": True,
                "source": "embedded",
                "label": "已内置绿色 Strata（CUDA 13）",
                "python": str(py),
                "server": str(srv),
                "cwd": str(embedded_root),
                "components_dir": str(embedded_root),
            }

    # 3. 自动回退检测本机 %LOCALAPPDATA%\Strata\components\control\<latest>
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
    return {"found": False, "source": "none", "label": "未安装 llama.cpp"}


def scan_local_models() -> list:
    """扫描项目 models/ 下的 .gguf 与 .json 预设，同时自动识别本机已调优好的 Strata 游戏 NPC 预设。"""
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
        is_ablit = "apex" in jp.name.lower() or "ablit" in jp.name.lower()
        items.append({
            "id": f"strata_cfg:{jp.name}",
            "name": f"{jp.stem}（{'去审查 · ' if is_ablit else ''}Strata 调优预设）",
            "kind": "strata_config",
            "path": str(jp),
            "size_gb": 14.4 if "apex" in jp.name.lower() else 0.0,
            "engine_hint": "strata",
            "badge": "Strata 去审查预设" if is_ablit else "Strata 预设",
        })

    return items


def get_recommended_bundle(tier: str, gpu: dict, mirror: str = "hf-mirror") -> dict:
    """按硬件档位返回唯一主推模型（标准版 + 可选去审查版）与推荐引擎。"""
    def _pick(edition: str):
        for m in MODEL_CATALOG:
            if m["edition"] == edition and tier in m["tiers"]:
                return dict(m)
        for m in MODEL_CATALOG:
            if m["edition"] == edition:
                return dict(m)
        return dict(MODEL_CATALOG[0])

    model_std = _pick("standard")
    model_std["download_url"] = build_download_url(model_std, mirror)
    model_std["installed"] = (MODELS_DIR / model_std["filename"]).is_file()

    model_unc = _pick("uncensored")
    model_unc["download_url"] = build_download_url(model_unc, mirror)
    model_unc["installed"] = (MODELS_DIR / model_unc["filename"]).is_file()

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
        engine["embedded"] = strata_info.get("source") == "embedded"
        engine["status_text"] = strata_info["label"]
    else:
        engine["installed"] = llama_info["found"]
        engine["embedded"] = str(llama_info.get("source", "")).startswith("embedded")
        engine["status_text"] = llama_info["label"]

    return {
        "tier": tier,
        "engine": engine,
        "model": model_std,
        "model_standard": model_std,
        "model_uncensored": model_unc,
        "strata_detected": strata_info,
        "llama_detected": llama_info,
        "all_models": [
            dict(
                m,
                download_url=build_download_url(m, mirror),
                installed=(MODELS_DIR / m["filename"]).is_file(),
                is_recommended=(m["id"] in (model_std["id"], model_unc["id"])),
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
