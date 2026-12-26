# -*- coding: utf-8 -*-
"""
catalog.py —— 经过实测验证的引擎与模型推荐目录（标准版 + 可选去审查版）。
内嵌双引擎架构：
  1. runtime/llama-vulkan/llama-server.exe（全平台通吃：N卡任意驱动/A卡/核显，直接运行任意 .gguf）
  2. runtime/strata-cuda13/（内嵌绿色 Python 3.12 + Strata CUDA 13，运行高阶 Strata 调优预设）
支持单文件与多文件分片（如 00001/00002）自动连续断点续传下载。
"""

import io
import json
import os
import re
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from .config import MODELS_DIR, RUNTIME_DIR

ENGINE_CATALOG = [
    {
        "id": "llama-cpp-vulkan",
        "name": "llama.cpp 通用引擎（已内置 · 全显卡免驱动烦恼）",
        "kind": "llama_cpp",
        "cuda_req": 0,
        "bundled_rel": "runtime/llama-vulkan",
        "desc": "已随本包内置（仅 29.7 MB）。同时支持 NVIDIA 任意版本驱动、AMD 独显与核显，拖入任意 .gguf 点启动直接运行。",
        "download_url": "https://github.com/ggml-org/llama.cpp/releases",
        "install_steps": [
            "本引擎已内置在 runtime/llama-vulkan/llama-server.exe，无需手动安装。",
        ],
    },
    {
        "id": "strata-cuda13",
        "name": "Strata Qwen4 极速引擎（已内置 · CUDA 13 + Python）",
        "kind": "strata",
        "cuda_req": 13,
        "bundled_rel": "runtime/strata-cuda13",
        "desc": "已随本包内置完整绿色 Python 与 Strata CUDA 13 内核，用于运行 Qwen4-35B-A3B 专属调优预设（.json）。",
        "download_url": "https://github.com/strata-ai/strata/releases",
        "install_steps": [
            "本引擎已内置在 runtime/strata-cuda13/，无需手动安装。",
        ],
    },
]

# 所有仓库与文件名均已通过 hf-mirror API 实测验证存在（零 404）
# 8G+32G 以上主推 Qwen4-35B-A3B；6G/16G 主推 MiniCPM5-15B-A2.5B；核显/极速纯显存主推 Nanbeige4.3-3B
MODEL_CATALOG = [
    {
        "id": "qwen4-35b-iq3xxs-std",
        "name": "Qwen4-35B-A3B · Unsloth UD-IQ3_XXS（8G+32G 主推）",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["mid_8g", "high_12g"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 26.76,
        "vram_min_gb": 8,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf",
        "hf_repo": "unsloth/Qwen4-35B-A3B-GGUF",
        "files": [
            {
                "remote": "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf",
                "local": "Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf",
                "size_gb": 16.03,
            },
            {
                "remote": "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf",
                "local": "Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf",
                "size_gb": 10.73,
            },
        ],
        "tags": ["35B MoE", "标准旗舰", "自动下齐双分片", "8G显存+32G内存"],
        "summary": "8G+32G 以上配置首选主力！35B MoE 满血智商与长期人设记忆，点击下载自动连下双分片，留 3+8 空间供环世界流畅运行。",
    },
    {
        "id": "qwen4-35b-iq3xxs-ablit",
        "name": "Qwen4-35B-A3B · UD-IQ3_XXS（剧情扮演版）",
        "edition": "uncensored",
        "edition_label": "剧情扮演版",
        "tiers": ["mid_8g", "high_12g", "ultra_24g"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 26.76,
        "vram_min_gb": 8,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-RP-UD-IQ3_XXS-00001-of-00002.gguf",
        "hf_repo": "huihui-ai/Huihui-Qwen4-35B-A3B-abliterated-GGUF",
        "files": [
            {
                "remote": "unsloth/UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf",
                "local": "Qwen4-35B-A3B-RP-UD-IQ3_XXS-00001-of-00002.gguf",
                "size_gb": 16.03,
            },
            {
                "remote": "unsloth/UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf",
                "local": "Qwen4-35B-A3B-RP-UD-IQ3_XXS-00002-of-00002.gguf",
                "size_gb": 10.73,
            },
        ],
        "tags": ["35B MoE", "剧情扮演推荐", "自动下齐双分片", "8G显存+32G内存"],
        "summary": "高智商 35B MoE 剧情扮演版，拒绝说教、殖民地人设对话更放得开；点击下载会自动连下 00001 与 00002 两个分片。",
    },
    {
        "id": "qwen4-35b-iq4xs",
        "name": "Qwen4-35B-A3B · Unsloth UD-IQ4_XS（24G 高精旗舰）",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["ultra_24g"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 29.84,
        "vram_min_gb": 16,
        "ram_min_gb": 32,
        "filename": "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
        "hf_repo": "unsloth/Qwen4-35B-A3B-GGUF",
        "files": [
            {
                "remote": "UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
                "local": "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf",
                "size_gb": 19.11,
            },
            {
                "remote": "UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf",
                "local": "Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf",
                "size_gb": 10.73,
            },
        ],
        "tags": ["35B MoE", "高精度标准版", "自动下齐双分片", "大显存专享"],
        "summary": "Unsloth 动态 4-bit 高精度量化，自动连续下载完整双分片，适合大显存玩家满血畅玩。",
    },
    {
        "id": "minicpm5-15b-iq4xs",
        "name": "MiniCPM5-15B-A2.5B · IQ4_XS（6G–8G / 16G内存主力）",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["low_6g"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 7.58,
        "vram_min_gb": 6,
        "ram_min_gb": 16,
        "filename": "MiniCPM5-15B-A2.5B.IQ4_XS.gguf",
        "hf_repo": "mradermacher/MiniCPM5-15B-A2.5B-GGUF",
        "files": [
            {"remote": "MiniCPM5-15B-A2.5B.IQ4_XS.gguf", "local": "MiniCPM5-15B-A2.5B.IQ4_XS.gguf", "size_gb": 7.58},
        ],
        "tags": ["15B/2.5B激活 MoE", "单文件 7.58GB", "中文自然极速", "16G内存甜点"],
        "summary": "面壁智能 12 月新端侧 MoE（仅 2.5B 激活），单文件免分片、中文极自然且速度飞快，完美契合 6G–8G 显存 + 16G 内存。",
    },
    {
        "id": "minicpm5-15b-atomic-rp",
        "name": "MiniCPM5-15B-A2.5B · AtomicChat Q4_K_M（剧情扮演版）",
        "edition": "uncensored",
        "edition_label": "剧情扮演版",
        "tiers": ["low_6g"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 8.66,
        "vram_min_gb": 6,
        "ram_min_gb": 16,
        "filename": "MiniCPM5-15B-A2.5B-Uncensored-AD-Q4_K_M.gguf",
        "hf_repo": "AtomicChat/MiniCPM5-15B-A2.5B-Uncensored-GGUF",
        "files": [
            {
                "remote": "MiniCPM5-15B-A2.5B-Uncensored-AD-Q4_K_M.gguf",
                "local": "MiniCPM5-15B-A2.5B-Uncensored-AD-Q4_K_M.gguf",
                "size_gb": 8.66,
            },
        ],
        "tags": ["15B/2.5B激活 MoE", "剧情扮演推荐", "单文件 8.66GB", "16G内存甜点"],
        "summary": "AtomicChat 社区剧情扮演版，仅 2.5B 激活速度飞快，16G 内存主流电脑也能体验极高自由度的殖民者对话。",
    },
    {
        "id": "nanbeige43-3b-q6k",
        "name": "Nanbeige4.3-3B · Q6_K（核显 / 纯显存极速新王）",
        "edition": "standard",
        "edition_label": "标准官方",
        "tiers": ["cpu_lite"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 3.47,
        "vram_min_gb": 4,
        "ram_min_gb": 16,
        "filename": "Nanbeige4.3-3B-Q6_K.gguf",
        "hf_repo": "Nanbeige/Nanbeige4.3-3B-GGUF",
        "files": [
            {"remote": "Nanbeige4.3-3B-Q6_K.gguf", "local": "Nanbeige4.3-3B-Q6_K.gguf", "size_gb": 3.47},
        ],
        "tags": ["4.17B 循环架构", "20B以下智商第一", "单文件 3.47GB", "纯显存秒跑"],
        "summary": "南北阁 12 月开源循环架构小钢炮（20B 以下开源智商第一），3.47 GB 可整包塞进低显存，中文与 JSONL 稳定性俱佳。",
    },
    {
        "id": "nanbeige43-3b-q4km",
        "name": "Nanbeige4.3-3B · Q4_K_M（超轻入门版）",
        "edition": "uncensored",
        "edition_label": "超轻备选",
        "tiers": ["cpu_lite"],
        "recommended_engine": "llama-cpp-vulkan",
        "size_gb": 2.60,
        "vram_min_gb": 4,
        "ram_min_gb": 16,
        "filename": "Nanbeige4.3-3B-Q4_K_M.gguf",
        "hf_repo": "Nanbeige/Nanbeige4.3-3B-GGUF",
        "files": [
            {"remote": "Nanbeige4.3-3B-Q4_K_M.gguf", "local": "Nanbeige4.3-3B-Q4_K_M.gguf", "size_gb": 2.60},
        ],
        "tags": ["4.17B 循环架构", "仅 2.60GB", "核显/老机畅玩"],
        "summary": "更小体积的 4-bit 量化版，核显或老笔记本也能零压力流畅体验殖民者日常聊天。",
    },
]


def build_file_url(repo: str, remote_path: str, mirror: str = "hf-mirror") -> str:
    host = "https://hf-mirror.com" if mirror == "hf-mirror" else "https://huggingface.co"
    return f"{host}/{repo}/resolve/main/{remote_path}?download=true"


def build_download_url(item: dict, mirror: str = "hf-mirror") -> str:
    first = (item.get("files") or [{}])[0]
    return build_file_url(item["hf_repo"], first.get("remote", item["filename"]), mirror)


def is_model_installed(item: dict) -> bool:
    files = item.get("files") or [{"local": item["filename"]}]
    return all((MODELS_DIR / f["local"]).is_file() for f in files)


def detect_strata_installation() -> dict:
    """探测内嵌绿色 Strata CUDA 13 引擎（优先）或本机已安装的 Strata。"""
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
                    "label": f"已内置 Strata {v.name}（CUDA 13 + Python）",
                    "python": str(py),
                    "server": str(srv),
                    "cwd": str(v),
                    "components_dir": str(embedded_root),
                }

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
    """探测内嵌或 PATH 中的 llama-server.exe（默认已内置 Vulkan 全显卡通用版）。"""
    candidates = [
        ("embedded-cuda13", "已内置 llama.cpp (CUDA 13)", RUNTIME_DIR / "llama-cuda13" / "llama-server.exe"),
        ("embedded-cuda12", "已内置 llama.cpp (CUDA 12)", RUNTIME_DIR / "llama-cuda12" / "llama-server.exe"),
        ("embedded-vulkan", "已内置 llama.cpp（全显卡通用 Vulkan）", RUNTIME_DIR / "llama-vulkan" / "llama-server.exe"),
        ("embedded-root", "已内置 llama.cpp", RUNTIME_DIR / "llama-server.exe"),
    ]
    for src, label, path in candidates:
        if path.is_file():
            return {"found": True, "source": src, "label": label, "exe": str(path)}
    found_path = shutil.which("llama-server")
    if found_path:
        return {"found": True, "source": "path", "label": "系统 PATH llama-server", "exe": found_path}
    return {"found": False, "source": "none", "label": "未检测到 llama-server.exe"}


def scan_local_models() -> list:
    """仅扫描项目 models/ 目录下的 .gguf 与 .json 预设（彻底零本机硬编码路径，自动跳过副分片）。"""
    items = []
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    for p in sorted(MODELS_DIR.glob("*.gguf")):
        # 跳过分片模型的副分片（例如 00002-of-00002），只显示主入口文件
        m_shard = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", p.name, re.I)
        if m_shard and int(m_shard.group(1)) > 1:
            continue
        try:
            size_gb = round(p.stat().st_size / (1024 ** 3), 2)
        except Exception:
            size_gb = 0.0
        is_ablit = any(k in p.name.lower() for k in ("ablit", "uncensored", "apex"))
        items.append({
            "id": f"gguf:{p.name}",
            "name": p.name,
            "kind": "gguf",
            "path": str(p),
            "size_gb": size_gb,
            "engine_hint": "llama_cpp",
            "badge": "本地去审查 GGUF" if is_ablit else "本地 GGUF",
        })

    for jp in sorted(MODELS_DIR.glob("*.json")):
        is_ablit = any(k in jp.name.lower() for k in ("ablit", "uncensored", "apex"))
        items.append({
            "id": f"strata_cfg:{jp.name}",
            "name": f"{jp.stem}（Strata 调优预设）",
            "kind": "strata_config",
            "path": str(jp),
            "size_gb": 0.0,
            "engine_hint": "strata",
            "badge": "Strata 去审查预设" if is_ablit else "Strata 预设",
        })

    return items


def get_recommended_bundle(tier: str, gpu: dict, mirror: str = "hf-mirror") -> dict:
    """按硬件档位返回唯一主推模型（标准版 + 可选去审查版）与内置双引擎状态。"""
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
    model_std["installed"] = is_model_installed(model_std)

    model_unc = _pick("uncensored")
    model_unc["download_url"] = build_download_url(model_unc, mirror)
    model_unc["installed"] = is_model_installed(model_unc)

    llama_info = detect_llama_cpp_installation()
    strata_info = detect_strata_installation()

    engine = dict(ENGINE_CATALOG[0])
    engine["installed"] = llama_info["found"]
    engine["embedded"] = str(llama_info.get("source", "")).startswith("embedded")
    if llama_info["found"] and strata_info["found"]:
        engine["status_text"] = "已内置双引擎（llama.cpp 全显卡通用 + Strata CUDA 13）"
    elif llama_info["found"]:
        engine["status_text"] = llama_info["label"]
    elif strata_info["found"]:
        engine = dict(ENGINE_CATALOG[1])
        engine["installed"] = True
        engine["embedded"] = strata_info.get("source") == "embedded"
        engine["status_text"] = strata_info["label"]
    else:
        engine["status_text"] = "未检测到内置引擎"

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
                installed=is_model_installed(m),
                is_recommended=(m["id"] in (model_std["id"], model_unc["id"])),
            )
            for m in MODEL_CATALOG
        ],
        "all_engines": ENGINE_CATALOG,
        "local_models": scan_local_models(),
    }


class DownloadManager:
    """支持单文件与多分片自动连续下载（带 HTTP Range 断点续传）。"""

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
        if is_model_installed(item):
            return True, f"模型已就绪：{item['filename']}"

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

        t = threading.Thread(target=self._worker, args=(model_id, item, mirror, cancel_ev), daemon=True)
        t.start()
        return True, "已开始后台下载（支持断点续传）"

    def _worker(self, task_id: str, item: dict, mirror: str, cancel_ev: threading.Event):
        files = item.get("files") or [{"remote": item["filename"], "local": item["filename"], "size_gb": item["size_gb"]}]
        total_files = len(files)
        completed_bytes_before = 0
        est_total_all = sum(int(f.get("size_gb", 1.0) * (1024 ** 3)) for f in files)

        try:
            for idx, f_spec in enumerate(files, start=1):
                dest = MODELS_DIR / f_spec["local"]
                if dest.is_file():
                    completed_bytes_before += dest.stat().st_size
                    continue
                part = dest.with_suffix(dest.suffix + ".part")
                url = build_file_url(item["hf_repo"], f_spec["remote"], mirror)
                existing = part.stat().st_size if part.is_file() else 0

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
                    file_total = (existing + int(cl)) if (cl and cl.isdigit()) else int(f_spec.get("size_gb", 1.0) * (1024 ** 3))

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
                                all_done = completed_bytes_before + done
                                all_tot = max(est_total_all, completed_bytes_before + file_total)
                                pct = round(min(99.9, all_done * 100.0 / max(1, all_tot)), 1)
                                shard_tag = f"分片 {idx}/{total_files} · " if total_files > 1 else ""
                                with self._lock:
                                    ti = self._tasks[task_id]
                                    ti["downloaded_bytes"] = all_done
                                    ti["total_bytes"] = all_tot
                                    ti["speed_mb_s"] = round(speed, 1)
                                    ti["percent"] = pct
                                    ti["message"] = f"{shard_tag}{all_done / (1024**3):.2f} / {all_tot / (1024**3):.2f} GB"
                                t_last = now
                                b_last = done

                part.replace(dest)
                completed_bytes_before += dest.stat().st_size

            with self._lock:
                ti = self._tasks[task_id]
                ti["state"] = "done"
                ti["percent"] = 100.0
                ti["speed_mb_s"] = 0.0
                ti["message"] = "下载完成，已就绪"
        except Exception as exc:
            with self._lock:
                ti = self._tasks[task_id]
                ti["state"] = "error"
                ti["speed_mb_s"] = 0.0
                ti["message"] = f"下载中断：{exc}（支持断点续传，可点击重试）"

    def start_engine_download(self) -> tuple:
        """当用户误下纯源码导致缺少内置引擎时，一键自动下载并解压全显卡通用 llama.cpp Vulkan 引擎（约 30MB）。"""
        task_id = "engine-llama-vulkan"
        dst = RUNTIME_DIR / "llama-vulkan"
        if (dst / "llama-server.exe").is_file():
            return True, "通用引擎已存在，无需重复下载"

        with self._lock:
            cur = self._tasks.get(task_id)
            if cur and cur.get("state") == "downloading":
                return True, "引擎正在下载中"
            self._tasks[task_id] = {
                "id": task_id,
                "name": "llama.cpp 全显卡通用引擎 (Vulkan)",
                "filename": "llama-server.exe",
                "url": "https://github.com/ggml-org/llama.cpp/releases",
                "state": "downloading",
                "downloaded_bytes": 0,
                "total_bytes": 30 * 1024 * 1024,
                "speed_mb_s": 0.0,
                "percent": 5.0,
                "message": "正在查询最新 llama.cpp 发布版本...",
            }

        threading.Thread(target=self._engine_worker, args=(task_id, dst), daemon=True).start()
        return True, "已开始后台自动下载并安装通用引擎（约 30MB）"

    def _engine_worker(self, task_id: str, dst: Path):
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10",
                headers={"User-Agent": "RimTalk-Local-Studio/1.0"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                rels = json.loads(resp.read().decode("utf-8"))
            url = ""
            total_est = 30 * 1024 * 1024
            for rel in rels:
                for a in rel.get("assets") or []:
                    if str(a.get("name") or "").endswith("bin-win-vulkan-x64.zip"):
                        url = a["browser_download_url"]
                        total_est = int(a.get("size") or total_est)
                        break
                if url:
                    break
            if not url:
                raise RuntimeError("未找到 Windows Vulkan 发布包")

            buf = io.BytesIO()
            req2 = urllib.request.Request(url, headers={"User-Agent": "RimTalk-Local-Studio/1.0"})
            with urllib.request.urlopen(req2, timeout=120) as resp:
                cl = resp.headers.get("Content-Length")
                total = int(cl) if (cl and cl.isdigit()) else total_est
                done = 0
                t_last = time.perf_counter()
                b_last = 0
                while True:
                    chunk = resp.read(128 * 1024)
                    if not chunk:
                        break
                    buf.write(chunk)
                    done += len(chunk)
                    now = time.perf_counter()
                    if now - t_last >= 0.3:
                        spd = (done - b_last) / max(0.01, now - t_last) / (1024 * 1024)
                        with self._lock:
                            ti = self._tasks[task_id]
                            ti["downloaded_bytes"] = done
                            ti["total_bytes"] = total
                            ti["speed_mb_s"] = round(spd, 1)
                            ti["percent"] = round(min(95.0, done * 95.0 / max(1, total)), 1)
                            ti["message"] = f"下载引擎 {done / (1024*1024):.1f} / {total / (1024*1024):.1f} MB"
                        t_last = now
                        b_last = done

            with self._lock:
                self._tasks[task_id]["message"] = "正在解压安装引擎..."
                self._tasks[task_id]["percent"] = 98.0

            dst.mkdir(parents=True, exist_ok=True)
            buf.seek(0)
            with zipfile.ZipFile(buf) as zf:
                zf.extractall(dst)

            with self._lock:
                ti = self._tasks[task_id]
                ti["state"] = "done"
                ti["percent"] = 100.0
                ti["speed_mb_s"] = 0.0
                ti["message"] = "通用引擎安装完成，已就绪！"
        except Exception as exc:
            with self._lock:
                ti = self._tasks[task_id]
                ti["state"] = "error"
                ti["speed_mb_s"] = 0.0
                ti["message"] = f"引擎下载失败：{exc}（请检查网络或从 Releases 下载完整绿色包）"
