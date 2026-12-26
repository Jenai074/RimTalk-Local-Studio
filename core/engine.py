# -*- coding: utf-8 -*-
"""
engine.py —— 本地推理引擎统一生命周期管理器。
支持：
  1. 内嵌/本机 Strata（CUDA 13，优先托管调优好的 .json 预设，自动注入防崩与省内存环境变量）
  2. 内嵌/本机 llama.cpp Server（托管任意 .gguf 模型）
  3. 外部引擎接管（检测端口已有健康服务时直接复用，防止重复启动爆显存）
"""

import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

from .catalog import detect_llama_cpp_installation, detect_strata_installation, scan_local_models
from .config import LOGS_DIR

CREATE_NO_WINDOW = 0x08000000


def _probe_openai_models(host: str, port: int, timeout: float = 1.5) -> tuple:
    """探测 OpenAI 兼容 /v1/models 端点，返回 (ok, model_ids)。"""
    url = f"http://{host}:{port}/v1/models"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "RimTalk-Local-Studio"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False, []
            data = json.loads(resp.read().decode("utf-8", "replace"))
            ids = [str(m.get("id") or "") for m in (data.get("data") or []) if isinstance(m, dict)]
            return True, [x for x in ids if x]
    except Exception:
        return False, []


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


class EngineManager:
    """管理本地模型推理引擎的启停、日志采集与健康状态。"""

    def __init__(self, cfg_mgr, hw_monitor):
        self.cfg_mgr = cfg_mgr
        self.hw_monitor = hw_monitor
        self._lock = threading.RLock()
        self._proc = None
        self._state = "stopped"  # stopped | starting | ready | external | error
        self._message = "引擎未启动"
        self._engine_label = ""
        self._model_label = ""
        self._started_at = 0.0
        self._logs = deque(maxlen=250)
        self._arena_active = None
        self._hot_experts = ""
        self._last_error = ""
        self._stop_monitor = threading.Event()
        self._monitor_thread = threading.Thread(target=self._health_loop, daemon=True)
        self._monitor_thread.start()

    def _append_log(self, line: str) -> None:
        line = (line or "").rstrip("\r\n")
        if not line:
            return
        ts = time.strftime("%H:%M:%S")
        with self._lock:
            self._logs.append(f"[{ts}] {line}")
            low = line.lower()
            if "expert arena" in low:
                self._arena_active = True
            elif "spilled experts" in low:
                self._arena_active = False
            m_hot = re.search(r"(\d+)\s*/\s*(\d+)\s*(?:hot|cached|slots)", line, re.I)
            if m_hot:
                self._hot_experts = f"{m_hot.group(1)}/{m_hot.group(2)}"

    def get_logs(self, limit: int = 120) -> list:
        with self._lock:
            return list(self._logs)[-max(1, min(250, limit)):]

    def status(self) -> dict:
        cfg = self.cfg_mgr.get()
        host = cfg["engine_host"]
        port = cfg["engine_port"]
        with self._lock:
            pid = self._proc.pid if (self._proc and self._proc.poll() is None) else None
            uptime = int(time.time() - self._started_at) if (self._started_at and pid) else 0
            return {
                "state": self._state,
                "message": self._message,
                "engine_label": self._engine_label,
                "model_label": self._model_label,
                "host": host,
                "port": port,
                "pid": pid,
                "uptime_s": uptime,
                "arena_active": self._arena_active,
                "hot_experts": self._hot_experts,
                "last_error": self._last_error,
            }

    def _pick_best_vulkan_device(self, exe_path: str) -> str:
        """探测 llama-server 可用 Vulkan 设备，优先选中独立显卡（避开双显卡本的核显 Vulkan0）。"""
        try:
            out = subprocess.check_output(
                [exe_path, "--list-devices"],
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3.5,
                creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            cands = []
            for ln in out.splitlines():
                m = re.search(r"(Vulkan\d+):\s*(.+?)\s*\((\d+)\s*MiB", ln)
                if not m:
                    continue
                dev_id, name, tot = m.group(1), m.group(2).strip(), int(m.group(3))
                low = name.lower()
                is_igpu = any(k in low for k in ("uhd graphics", "iris", "radeon(tm) graphics", "vega", "780m", "680m", "890m"))
                score = 0 if is_igpu else 10
                if "nvidia" in low or "rtx" in low or "gtx" in low:
                    score += 6
                elif "rx " in low or "arc" in low:
                    score += 5
                cands.append((score, tot, dev_id, name))
            if not cands:
                return ""
            cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
            chosen = cands[0]
            self._append_log(f"自动选定加速显卡：{chosen[2]} ({chosen[3]})")
            return chosen[2]
        except Exception:
            return ""

    def _resolve_target_model(self, cfg: dict) -> dict:
        local_models = scan_local_models()
        sel = cfg.get("selected_model") or ""
        if sel:
            for m in local_models:
                if m["id"] == sel or m["path"] == sel:
                    return m
            p = Path(sel)
            if p.is_file():
                kind = "strata_config" if p.suffix.lower() == ".json" else "gguf"
                return {
                    "id": sel,
                    "name": p.name,
                    "kind": kind,
                    "path": str(p),
                    "engine_hint": "strata" if kind == "strata_config" else "llama_cpp",
                }
        # 默认优先选 Strata 预设，其次第一个 GGUF
        for m in local_models:
            if m["kind"] == "strata_config":
                return m
        return local_models[0] if local_models else {}

    def start(self) -> tuple:
        cfg = self.cfg_mgr.get()
        host = cfg["engine_host"]
        port = cfg["engine_port"]
        mode = cfg["engine_mode"]

        with self._lock:
            if self._proc and self._proc.poll() is None:
                return True, "本地引擎已在运行中"

        # 先检查端口是否已有健康服务（避免重复启动爆显存）
        ok, models = _probe_openai_models(host, port, timeout=1.2)
        if ok:
            with self._lock:
                self._state = "external"
                self._engine_label = "已接管运行中的本地引擎"
                self._model_label = models[0] if models else cfg["default_model_alias"]
                self._message = f"检测到 {host}:{port} 已有就绪模型，已自动接管（防重复占显存）"
                self._last_error = ""
            self._append_log(self._message)
            return True, self._message

        if mode == "external":
            msg = f"当前为外部引擎模式，但 {host}:{port} 未检测到可用服务"
            with self._lock:
                self._state = "error"
                self._message = msg
                self._last_error = msg
            return False, msg

        target = self._resolve_target_model(cfg)
        if not target:
            msg = "未找到可用模型！请先在“安装模型与引擎”页一键下载推荐模型，或将 .gguf 放入 models/ 文件夹。"
            with self._lock:
                self._state = "error"
                self._message = msg
                self._last_error = msg
            return False, msg

        hw = self.hw_monitor.snapshot()
        rec = hw["recommendation"]

        cmd = []
        cwd = None
        env = os.environ.copy()
        engine_label = ""

        use_strata = (mode == "strata") or (mode == "auto" and target.get("kind") == "strata_config")
        if use_strata:
            strata = detect_strata_installation()
            if not strata["found"]:
                msg = "未检测到 Strata 引擎（请将 CUDA 13 引擎放入 runtime/strata-cuda13 或在本机安装 Strata）。"
                with self._lock:
                    self._state = "error"
                    self._message = msg
                    self._last_error = msg
                return False, msg

            cfg_path = target["path"] if target.get("kind") == "strata_config" else cfg.get("strata_config_path")
            if not cfg_path or not Path(cfg_path).is_file():
                msg = "Strata 模式需要对应的 .json 预设配置文件，请切换为 llama.cpp 模式或导入 Strata 预设。"
                with self._lock:
                    self._state = "error"
                    self._message = msg
                    self._last_error = msg
                return False, msg

            cmd = [
                strata["python"],
                strata["server"],
                "--engine", "strata",
                "--config", str(cfg_path),
                "--host", host,
                "--port", str(port),
            ]
            cwd = strata["cwd"]
            ram_keep = str(rec.get("ram_keep_gib", 8))
            env.update({
                "STRATA_NO_ACQUIRE": "1",
                "STRATA_COMPONENTS_DIR": strata["components_dir"],
                "STRATA_RESIDENT_HEADROOM_GIB": ram_keep,
                "STRATA_RAM_KEEP_GIB": ram_keep,
                "STRATA_ARENA_RAM_WAIT_S": "0",
                "STRATA_PF_SMALL": "0",
                "STRATA_PREFILL_LAYER_MAJOR": "0",
            })
            engine_label = strata["label"]
        else:
            llama = detect_llama_cpp_installation()
            if not llama["found"]:
                msg = "未检测到 llama-server.exe（请将其放入 runtime/llama-cuda13/ 或在“引擎与模型”页下载）。"
                with self._lock:
                    self._state = "error"
                    self._message = msg
                    self._last_error = msg
                return False, msg

            ctx_len = str(min(16384, int(rec.get("context_len", 16384))))
            # 按硬件显存档位自动控制 GPU offload 与 MoE 专家卸载，严格保留 3G 显存给环世界
            vram_gb = hw["gpu"].get("total_gib", 0.0) if hw["gpu"].get("available") else 0.0
            size_gb = float(target.get("size_gb") or 0.0)
            name_low = str(target.get("name") or "").lower()
            is_moe = any(k in name_low for k in ("35b-a3b", "a2.5b", "moe"))
            extra_flags = ["-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"]

            # 双显卡笔记本（如 Intel 核显 Vulkan0 + RTX 独显 Vulkan1）自动锁定独显，避免模型误跑在核显上
            vk_dev = self._pick_best_vulkan_device(llama["exe"])
            if vk_dev:
                extra_flags.extend(["--device", vk_dev])

            if not hw["gpu"].get("available"):
                ngl = "0"
            elif is_moe and size_gb > max(1.0, vram_gb - 3.0):
                # MoE 大模型超出留 3G 后的可用显存时，稠密层与 KV 进显存、MoE 专家走内存，防爆显存且提速
                ngl = "99"
                extra_flags.append("--cpu-moe")
            elif size_gb > 0 and (vram_gb - 3.0) < size_gb:
                ratio = max(0.15, min(0.85, (vram_gb - 3.0) / max(1.0, size_gb)))
                ngl = str(max(8, int(round(36 * ratio))))
            else:
                ngl = "99"
            cmd = [
                llama["exe"],
                "-m", str(target["path"]),
                "--host", host,
                "--port", str(port),
                "-c", ctx_len,
                "-ngl", ngl,
                *extra_flags,
                "--alias", cfg.get("default_model_alias") or "rimtalk-local",
            ]
            cwd = str(Path(llama["exe"]).parent)
            engine_label = llama["label"]

        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception as exc:
            msg = f"引擎拉起失败：{exc}"
            with self._lock:
                self._state = "error"
                self._message = msg
                self._last_error = msg
            self._append_log(msg)
            return False, msg

        with self._lock:
            self._proc = proc
            self._state = "starting"
            self._engine_label = engine_label
            self._model_label = target.get("name", "")
            self._started_at = time.time()
            self._arena_active = None
            self._hot_experts = ""
            self._last_error = ""
            self._message = f"正在加载模型：{self._model_label}（首次加载约需 15–30 秒）..."

        self._append_log(f"启动命令：{' '.join(cmd)}")
        threading.Thread(target=self._pump_output, args=(proc,), daemon=True).start()
        return True, "引擎正在启动，请稍候..."

    def _pump_output(self, proc: subprocess.Popen) -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                self._append_log(line)
        except Exception:
            pass
        rc = proc.wait()
        with self._lock:
            if self._proc is proc:
                self._proc = None
                if self._state != "stopped":
                    self._state = "error" if rc != 0 else "stopped"
                    self._message = f"引擎已退出（退出码 {rc}）"
                    if rc != 0:
                        self._last_error = self._message
        self._append_log(f"引擎进程结束，退出码={rc}")

    def stop(self) -> tuple:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._state = "stopped"
            self._message = "引擎已停止，显存已释放"
            self._started_at = 0.0
            self._arena_active = None
            self._hot_experts = ""

        if proc is not None and proc.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=6,
                        creationflags=CREATE_NO_WINDOW,
                    )
                else:
                    proc.terminate()
                    proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            self._append_log("已优雅终止引擎进程树并释放显存")
            return True, "引擎已停止"
        return True, "当前无托管中的引擎进程"

    def _health_loop(self) -> None:
        while not self._stop_monitor.is_set():
            try:
                cfg = self.cfg_mgr.get()
                host, port = cfg["engine_host"], cfg["engine_port"]
                with self._lock:
                    proc = self._proc
                    st = self._state

                if proc is not None and proc.poll() is None:
                    if st == "starting":
                        ok, models = _probe_openai_models(host, port, timeout=1.0)
                        if ok:
                            with self._lock:
                                if self._proc is proc:
                                    self._state = "ready"
                                    if models:
                                        self._model_label = models[0]
                                    self._message = f"模型已就绪（{host}:{port}），可以开始游玩环世界！"
                            self._append_log("健康检查通过：/v1/models 响应正常")
                elif st in ("external", "stopped"):
                    if st == "external" and not _port_open(host, port, timeout=0.6):
                        with self._lock:
                            self._state = "stopped"
                            self._message = "外部引擎已断开"
            except Exception:
                pass
            self._stop_monitor.wait(1.5)
