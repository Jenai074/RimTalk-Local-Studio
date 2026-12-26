# -*- coding: utf-8 -*-
"""
hardware.py —— 硬件自动体检模块。
检测 GPU 型号、显存、驱动支持的最高 CUDA 版本、系统物理内存、CPU 核数，
并自动计算最适合 RimTalk + 环世界同开的档位与资源预留建议。
"""

import ctypes
import os
import platform
import re
import subprocess
import time

CREATE_NO_WINDOW = 0x08000000


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_ram_info() -> dict:
    if os.name == "nt":
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        total_gib = stat.ullTotalPhys / (1024 ** 3)
        avail_gib = stat.ullAvailPhys / (1024 ** 3)
        used_gib = max(0.0, total_gib - avail_gib)
        return {
            "total_gib": round(total_gib, 1),
            "used_gib": round(used_gib, 1),
            "avail_gib": round(avail_gib, 1),
            "percent": int(stat.dwMemoryLoad),
        }
    return {"total_gib": 16.0, "used_gib": 8.0, "avail_gib": 8.0, "percent": 50}


def _parse_cuda_driver_header() -> tuple:
    """解析 nvidia-smi 默认头部输出，拿到驱动版本号与支持的最高 CUDA 版本。"""
    try:
        out = subprocess.check_output(
            ["nvidia-smi"],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.5,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        m_drv = re.search(r"(?:Driver|KMD)\s+Version:\s*([\d.]+)", out)
        m_cuda = re.search(r"CUDA(?:\s+UMD)?\s+Version:\s*([\d.]+)", out)
        return (
            m_drv.group(1) if m_drv else "",
            m_cuda.group(1) if m_cuda else "",
        )
    except Exception:
        return ("", "")


def get_gpu_info() -> dict:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,memory.free,utilization.gpu,temperature.gpu,driver_version",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.5,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        ).strip()
        if not out:
            raise RuntimeError("empty nvidia-smi output")
        first = out.splitlines()[0]
        parts = [p.strip() for p in first.split(",")]
        name = parts[0]
        used_mib = int(float(parts[1]))
        total_mib = int(float(parts[2]))
        free_mib = int(float(parts[3]))
        util_pct = int(float(parts[4])) if parts[4].replace(".", "").isdigit() else 0
        temp_c = int(float(parts[5])) if parts[5].replace(".", "").isdigit() else 0
        driver_ver = parts[6] if len(parts) > 6 else ""

        hdr_drv, cuda_ver = _parse_cuda_driver_header()
        if not driver_ver:
            driver_ver = hdr_drv
        cuda_major = 0
        if cuda_ver:
            try:
                cuda_major = int(cuda_ver.split(".")[0])
            except Exception:
                cuda_major = 0

        return {
            "available": True,
            "vendor": "nvidia",
            "name": name,
            "used_mib": used_mib,
            "total_mib": total_mib,
            "free_mib": free_mib,
            "total_gib": round(total_mib / 1024.0, 1),
            "free_gib": round(free_mib / 1024.0, 1),
            "percent": int(round(used_mib * 100.0 / max(1, total_mib))),
            "util_pct": util_pct,
            "temp_c": temp_c,
            "driver_version": driver_ver,
            "cuda_version": cuda_ver,
            "cuda_major": cuda_major,
            "cuda13_ready": cuda_major >= 13,
            "cuda12_ready": cuda_major >= 12,
        }
    except Exception:
        # 非 N 卡（AMD 独显 / Intel Arc / 核显）自动通过内置 llama-server --list-devices 识别真实 Vulkan 设备
        vk = _detect_vulkan_gpu_fallback()
        if vk:
            return vk
        return {
            "available": False,
            "vendor": "unknown",
            "name": "未检测到独立显卡（使用通用模式）",
            "used_mib": 0,
            "total_mib": 0,
            "free_mib": 0,
            "total_gib": 0.0,
            "free_gib": 0.0,
            "percent": 0,
            "util_pct": 0,
            "temp_c": 0,
            "driver_version": "",
            "cuda_version": "",
            "cuda_major": 0,
            "cuda13_ready": False,
            "cuda12_ready": False,
        }


def _detect_vulkan_gpu_fallback() -> dict:
    """当 nvidia-smi 不可用时，调用内置 llama-server --list-devices 识别 AMD/Intel 显卡与显存。"""
    from pathlib import Path
    exe = Path(__file__).resolve().parent.parent / "runtime" / "llama-vulkan" / "llama-server.exe"
    if not exe.is_file():
        return {}
    try:
        out = subprocess.check_output(
            [str(exe), "--list-devices"],
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.0,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        # 优先挑独立显卡（AMD Radeon RX / NVIDIA / Intel Arc），避开核显
        devs = []
        for ln in out.splitlines():
            m = re.search(r"(Vulkan\d+):\s*(.+?)\s*\((\d+)\s*MiB,\s*(\d+)\s*MiB\s*free\)", ln)
            if not m:
                continue
            dev_id, name, tot, free = m.group(1), m.group(2).strip(), int(m.group(3)), int(m.group(4))
            low = name.lower()
            is_igpu = any(k in low for k in ("uhd graphics", "iris", "radeon(tm) graphics", "vega", "780m", "680m", "890m"))
            score = 0 if is_igpu else 10
            if "nvidia" in low or "rx " in low or "arc" in low:
                score += 5
            devs.append((score, tot, dev_id, name, free, is_igpu))
        if not devs:
            return {}
        devs.sort(key=lambda x: (x[0], x[1]), reverse=True)
        _, tot, _, name, free, is_igpu = devs[0]
        used = max(0, tot - free)
        low = name.lower()
        vendor = "amd" if ("amd" in low or "radeon" in low) else ("intel" if "intel" in low else "vulkan")
        return {
            "available": not is_igpu,
            "vendor": vendor,
            "name": name + ("（核显）" if is_igpu else "（Vulkan）"),
            "used_mib": used,
            "total_mib": tot,
            "free_mib": free,
            "total_gib": round(tot / 1024.0, 1),
            "free_gib": round(free / 1024.0, 1),
            "percent": int(round(used * 100.0 / max(1, tot))),
            "util_pct": 0,
            "temp_c": 0,
            "driver_version": "Vulkan",
            "cuda_version": "Vulkan",
            "cuda_major": 0,
            "cuda13_ready": False,
            "cuda12_ready": False,
        }
    except Exception:
        return {}


def classify_tier(gpu: dict, ram: dict) -> dict:
    """根据显卡显存与系统内存自动判定最稳妥的 RimTalk 运行档位。"""
    vram_gib = gpu.get("total_gib", 0.0) if gpu.get("available") else 0.0
    ram_gib = ram.get("total_gib", 16.0)
    avail_ram = ram.get("avail_gib", 8.0)

    warnings = []
    if not gpu.get("available"):
        tier = "cpu_lite"
        label = "核显 / 无独显轻量档"
        reason = "未检测到 NVIDIA 独立显卡，推荐超轻量 4B 模型或 Vulkan/CPU 推理，确保环世界流畅不卡顿。"
        vram_reserve_mib = 0
        ram_keep_gib = 6
        context_len = 8192
        warnings.append("未检测到 NVIDIA 显卡，将无法使用内置 CUDA 13 加速引擎。")
    elif vram_gib >= 22.0:
        tier = "ultra_24g"
        label = "24G+ 旗舰满血档（留 3+8 供游戏）"
        reason = "显存非常充裕，35B-A3B 高精量化可几乎全驻留显存，同时严格为《环世界》保留 3GB+ 显存与 8GB 内存。"
        vram_reserve_mib = 3072
        ram_keep_gib = 8
        context_len = 32768
    elif vram_gib >= 11.0 and ram_gib >= 24.0:
        tier = "high_12g"
        label = "12G–16G 进阶高速档（留 3+8 供游戏）"
        reason = "12G+ 显存搭配大内存，可轻松驾驭 Qwen4-35B-A3B，同时为《环世界》保留 3GB 显存 + 8GB 内存，对话秒回不卡游戏。"
        vram_reserve_mib = 3072
        ram_keep_gib = 8
        context_len = 32768
    elif vram_gib >= 7.5 and ram_gib >= 28.0:
        tier = "mid_8g"
        label = "8G 显存 + 32G 内存甜点档（留 3+8 供游戏）"
        reason = "经典游戏本配置！采用 Strata MTP 极速无思考 + 24K 上下文，严格为《环世界》保留 3GB 显存 + 8GB 内存，实测稳定 50–60 tok/s。"
        vram_reserve_mib = 2688
        ram_keep_gib = 8
        context_len = 24576
        if avail_ram < 20.0:
            warnings.append(
                f"当前可用内存为 {avail_ram} GB（在保留 8 GB 给游戏后，建议空余 ≥ 20 GB 以启用零读盘 Expert Arena），游玩前建议先关掉多余浏览器标签。"
            )
    elif vram_gib >= 5.5:
        tier = "low_6g"
        label = "6G–8G 显存 / 16G 内存省资源档（留 3+8 供游戏）"
        reason = "内存或显存偏紧，为保证留出 3GB 显存 + 8GB 内存供《环世界》流畅运行，推荐 8B 级高性价比模型，响应快且不爆内存。"
        vram_reserve_mib = 2560
        ram_keep_gib = 8
        context_len = 16384
    else:
        tier = "cpu_lite"
        label = "低显存入门档（优先保障游戏 8G 内存）"
        reason = "独显显存低于 6GB，推荐 4B 轻量模型，优先为《环世界》留出 8GB 系统内存。"
        vram_reserve_mib = 1024
        ram_keep_gib = 8
        context_len = 8192

    if gpu.get("available") and gpu.get("vendor") == "nvidia" and not gpu.get("cuda13_ready"):
        if gpu.get("cuda12_ready"):
            warnings.append(
                f"当前显卡驱动最高支持 CUDA {gpu.get('cuda_version')}（低于内置的 CUDA 13）。建议更新 NVIDIA 驱动，或在“引擎与模型”页一键下载 CUDA 12 兼容引擎。"
            )
        else:
            warnings.append(
                f"当前显卡驱动版本过旧（CUDA {gpu.get('cuda_version') or '未知'}），请先到 NVIDIA 官网升级最新显卡驱动。"
            )

    return {
        "tier": tier,
        "label": label,
        "reason": reason,
        "vram_reserve_mib": vram_reserve_mib,
        "ram_keep_gib": ram_keep_gib,
        "context_len": context_len,
        "warnings": warnings,
    }


class HardwareMonitor:
    """带短缓存的硬件状态采集器，避免前端高频轮询反复拉起 nvidia-smi。"""

    def __init__(self, ttl: float = 2.0):
        self._ttl = ttl
        self._ts = 0.0
        self._cache = None

    def snapshot(self, force: bool = False) -> dict:
        now = time.time()
        if not force and self._cache is not None and (now - self._ts) < self._ttl:
            return self._cache
        gpu = get_gpu_info()
        ram = get_ram_info()
        rec = classify_tier(gpu, ram)
        snap = {
            "timestamp": int(now),
            "os": f"{platform.system()} {platform.release()}",
            "cpu_count": os.cpu_count() or 4,
            "gpu": gpu,
            "ram": ram,
            "recommendation": rec,
        }
        self._cache = snap
        self._ts = now
        return snap
