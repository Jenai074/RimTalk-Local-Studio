#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rimtalk_launcher.py —— RimTalk 本地 AI 助手主入口。
一体化托管：
  - 控制面板 UI 服务（默认 http://127.0.0.1:18680）
  - RimTalk 专属 OpenAI 兼容中转（默认 http://127.0.0.1:8081/v1）
  - 本地推理引擎子进程（Strata CUDA 13 / llama.cpp，默认 127.0.0.1:18500）
"""

import atexit
import json
import mimetypes
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from core.catalog import DownloadManager, get_recommended_bundle
from core.config import ConfigManager, MODELS_DIR, PROJECT_DIR, RUNTIME_DIR
from core.engine import EngineManager, _probe_openai_models
from core.hardware import HardwareMonitor
from core.rimtalk_proxy import (
    RimTalkProxyRuntime,
    colon_to_jsonl,
    compact_jsonl,
    compress_rim_memory_list,
    _MOOD_MAP,
)

UI_DIR = PROJECT_DIR / "ui"
EDGE_PROFILE = PROJECT_DIR / "edge-profile"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def _port_in_use(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except Exception:
        return False


def _open_app_window(url: str) -> None:
    """优先用 Edge 独立应用窗口打开（无地址栏、原生桌面体验），否则回退默认浏览器。"""
    if os.name == "nt":
        for exe in EDGE_CANDIDATES:
            if os.path.isfile(exe):
                try:
                    EDGE_PROFILE.mkdir(parents=True, exist_ok=True)
                    subprocess.Popen(
                        [
                            exe,
                            f"--app={url}",
                            f"--user-data-dir={EDGE_PROFILE}",
                            "--window-size=1180,780",
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return
                except Exception:
                    break
    try:
        webbrowser.open(url)
    except Exception:
        pass


class RimTalkStudioApp:
    def __init__(self):
        self.cfg_mgr = ConfigManager()
        self.hw = HardwareMonitor(ttl=2.0)
        self.downloads = DownloadManager()
        self.engine = EngineManager(self.cfg_mgr, self.hw)
        self.proxy = RimTalkProxyRuntime(self.cfg_mgr)

    def build_status(self, force_hw: bool = False) -> dict:
        cfg = self.cfg_mgr.get()
        hw = self.hw.snapshot(force=force_hw)
        tier = hw["recommendation"]["tier"] if cfg["profile_tier"] == "auto" else cfg["profile_tier"]
        bundle = get_recommended_bundle(tier, hw["gpu"], mirror=cfg.get("download_mirror", "hf-mirror"))
        return {
            "app_version": "0.1.0",
            "config": cfg,
            "hardware": hw,
            "catalog": bundle,
            "engine": self.engine.status(),
            "proxy": self.proxy.status(),
            "downloads": self.downloads.status(),
        }

    def run_diagnostics_check(self) -> dict:
        """执行 4 项全链路快速体检，供测试诊断页逐项展示结果与修复建议。"""
        t_all = time.perf_counter()
        st = self.build_status(force_hw=True)
        hw = st["hardware"]
        gpu = hw["gpu"]
        ram = hw["ram"]
        cat = st["catalog"]
        cfg = st["config"]
        checks = []

        # 1. 硬件与 CUDA 驱动检查
        if gpu["available"] and gpu["cuda13_ready"]:
            checks.append({
                "id": "hardware",
                "title": "显卡与 CUDA 13 驱动兼容性",
                "status": "ok",
                "detail": f"{gpu['name']} · 驱动 {gpu['driver_version']} · 支持 CUDA {gpu['cuda_version']} · 显存空闲 {gpu['free_mib']} MiB · 内存可用 {ram['avail_gib']} GB",
                "fix_hint": "",
            })
        elif gpu["available"]:
            checks.append({
                "id": "hardware",
                "title": "显卡与 CUDA 13 驱动兼容性",
                "status": "warn",
                "detail": f"{gpu['name']} · 当前驱动支持 CUDA {gpu['cuda_version'] or '未知'}（低于内置 CUDA 13）",
                "fix_hint": "请升级 NVIDIA 驱动至支持 CUDA 13 的版本，或在“引擎与模型”页切换 CUDA 12 / Vulkan 引擎。",
            })
        else:
            checks.append({
                "id": "hardware",
                "title": "显卡与 CUDA 13 驱动兼容性",
                "status": "warn",
                "detail": f"未检测到 NVIDIA 独立显卡 · 系统内存可用 {ram['avail_gib']} / {ram['total_gib']} GB",
                "fix_hint": "无独显机器建议使用 4B 轻量模型 + Vulkan/CPU 引擎。",
            })

        # 2. 引擎与本地模型文件检查
        eng_ok = bool(cat["engine"].get("installed"))
        model_cnt = len(cat.get("local_models") or [])
        if eng_ok and model_cnt > 0:
            checks.append({
                "id": "assets",
                "title": "本地引擎与模型文件就绪度",
                "status": "ok",
                "detail": f"引擎已就绪（{cat['engine']['status_text']}），已识别 {model_cnt} 个可用模型/预设",
                "fix_hint": "",
            })
        else:
            missing = []
            if not eng_ok:
                missing.append("推理引擎未就绪")
            if model_cnt == 0:
                missing.append("未找到本地 .gguf 模型或预设")
            checks.append({
                "id": "assets",
                "title": "本地引擎与模型文件就绪度",
                "status": "error",
                "detail": "、".join(missing),
                "fix_hint": "请前往“引擎与模型”页下载推荐模型，或将 .gguf 文件拖入 models/ 文件夹。",
            })

        # 3. 本地推理引擎端口探测
        t0 = time.perf_counter()
        eng_alive, models = _probe_openai_models(cfg["engine_host"], cfg["engine_port"], timeout=1.5)
        ms_eng = int((time.perf_counter() - t0) * 1000)
        if eng_alive:
            checks.append({
                "id": "engine_port",
                "title": f"推理引擎接口 ({cfg['engine_host']}:{cfg['engine_port']})",
                "status": "ok",
                "detail": f"/v1/models 响应正常（{ms_eng} ms），已挂载模型：{', '.join(models[:2]) or 'default'}",
                "fix_hint": "",
            })
        else:
            checks.append({
                "id": "engine_port",
                "title": f"推理引擎接口 ({cfg['engine_host']}:{cfg['engine_port']})",
                "status": "warn",
                "detail": "引擎尚未启动或仍在加载权重（未监听 /v1/models）",
                "fix_hint": "请点击顶部电源按钮或“总览监控”页的“启动本地模型”，等待加载完成后再复测。",
            })

        # 4. RimTalk 专属中转代理探测
        t1 = time.perf_counter()
        proxy_alive = self.proxy.status().get("running", False)
        ms_proxy = int((time.perf_counter() - t1) * 1000)
        if proxy_alive:
            checks.append({
                "id": "proxy_port",
                "title": f"RimTalk 专属中转 ({cfg['proxy_host']}:{cfg['proxy_port']})",
                "status": "ok",
                "detail": f"中转服务在线（{ms_proxy} ms），RimTalk 请填 http://{cfg['proxy_host']}:{cfg['proxy_port']}/v1",
                "fix_hint": "",
            })
        else:
            checks.append({
                "id": "proxy_port",
                "title": f"RimTalk 专属中转 ({cfg['proxy_host']}:{cfg['proxy_port']})",
                "status": "error",
                "detail": f"端口 {cfg['proxy_port']} 未监听（可能被其他程序占用）",
                "fix_hint": "请关闭占用 8081 端口的程序，或在配置文件中更换代理端口。",
            })

        ok_cnt = sum(1 for c in checks if c["status"] == "ok")
        return {
            "ok": ok_cnt == len(checks),
            "passed": ok_cnt,
            "total": len(checks),
            "elapsed_ms": int((time.perf_counter() - t_all) * 1000),
            "checks": checks,
        }

    def run_sandbox_test(self, mode: str, text: str) -> dict:
        """离线沙盒测试 RimTalk 中转规则，无需启动模型即可验证效果。"""
        raw = str(text or "")
        if mode == "jsonl":
            out = compact_jsonl(raw)
            how = "多行 JSON 压平"
            if out == raw:
                out = colon_to_jsonl(raw, {"阿强", "小雨", "兰迪"}, raw)
                how = "名字:台词 自动转 JSONL"
            changed = (out != raw)
            return {
                "ok": True,
                "mode": mode,
                "changed": changed,
                "summary": f"已修正（{how}），输出 {len([x for x in out.splitlines() if x.strip()])} 行标准 JSONL" if changed else "输入已是标准格式或无需修正",
                "before": raw,
                "after": out,
            }
        if mode == "memory":
            out = compress_rim_memory_list(raw)
            saved = max(0, len(raw) - len(out))
            return {
                "ok": True,
                "mode": mode,
                "changed": out != raw,
                "summary": f"成功折叠重复日常劳作：字符 {len(raw)} → {len(out)}（节省 {saved} 字）" if saved > 0 else "未发现可折叠的重复机械劳作（需包含“记忆列表”及 ≥6 条记录）",
                "before": raw,
                "after": out,
            }
        if mode == "mood":
            lines = raw.splitlines(True)
            new_lines = []
            hits = 0
            for ln in lines:
                if "Memory:" in ln:
                    ln2 = ln
                    for old, new in _MOOD_MAP:
                        if old in ln2:
                            ln2 = ln2.replace(old, new)
                            hits += 1
                    new_lines.append(ln2)
                else:
                    new_lines.append(ln)
            out = "".join(new_lines)
            return {
                "ok": True,
                "mode": mode,
                "changed": hits > 0,
                "summary": f"已柔化 {hits} 处易出戏的原版心情直译（仅修改 Memory: 行）" if hits > 0 else "未命中需修正的 Memory: 心情词条",
                "before": raw,
                "after": out,
            }
        return {"ok": False, "error": "不支持的沙盒测试模式"}

    def build_diagnostics_text(self) -> str:
        st = self.build_status(force_hw=True)
        lines = [
            "=== RimTalk 本地 AI 助手 · 诊断报告 ===",
            f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"应用版本: {st['app_version']}",
            "",
            "[1] 硬件体检",
            json.dumps(st["hardware"], indent=2, ensure_ascii=False),
            "",
            "[2] 引擎状态",
            json.dumps(st["engine"], indent=2, ensure_ascii=False),
            "",
            "[3] 代理状态",
            json.dumps(st["proxy"]["stats"], indent=2, ensure_ascii=False),
            "",
            "[4] 当前配置",
            json.dumps(st["config"], indent=2, ensure_ascii=False),
            "",
            "[5] 引擎日志（最近 80 行）",
            *self.engine.get_logs(80),
            "",
            "[6] 代理日志（最近 80 行）",
            *self.proxy.state.get_logs(80),
        ]
        return "\n".join(lines) + "\n"

    def shutdown(self) -> None:
        try:
            self.proxy.stop()
        except Exception:
            pass
        try:
            self.engine.stop()
        except Exception:
            pass


def _make_ui_handler(app: RimTalkStudioApp):
    class UIHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _send_json(self, obj: dict, status: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict:
            cl = int(self.headers.get("Content-Length") or "0")
            if cl <= 0:
                return {}
            try:
                return json.loads(self.rfile.read(cl).decode("utf-8"))
            except Exception:
                return {}

        def _serve_static(self, rel_path: str) -> None:
            if not rel_path or rel_path == "/":
                rel_path = "index.html"
            rel_path = rel_path.lstrip("/")
            target = (UI_DIR / rel_path).resolve()
            if not str(target).startswith(str(UI_DIR.resolve())) or not target.is_file():
                self.send_error(404, "Not Found")
                return
            ctype, _ = mimetypes.guess_type(str(target))
            if not ctype:
                ctype = "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            raw = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/api/status":
                qs = urllib.parse.parse_qs(parsed.query)
                force_hw = qs.get("force_hw", ["0"])[0] == "1"
                return self._send_json(app.build_status(force_hw=force_hw))

            if path == "/api/logs":
                return self._send_json({
                    "engine_logs": app.engine.get_logs(150),
                    "proxy_logs": app.proxy.state.get_logs(150),
                })

            if path == "/api/rep_memory":
                return self._send_json({"items": app.proxy.state.get_rep_memory()})

            if path == "/api/diagnostics":
                txt = app.build_diagnostics_text().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="rimtalk-diagnostics.txt"')
                self.send_header("Content-Length", str(len(txt)))
                self.end_headers()
                self.wfile.write(txt)
                return

            return self._serve_static(path)

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            body = self._read_json()

            if path == "/api/engine/start":
                ok, msg = app.engine.start()
                return self._send_json({"ok": ok, "message": msg, "engine": app.engine.status()})

            if path == "/api/engine/stop":
                ok, msg = app.engine.stop()
                return self._send_json({"ok": ok, "message": msg, "engine": app.engine.status()})

            if path == "/api/proxy/test":
                res = app.proxy.run_self_test()
                return self._send_json(res)

            if path == "/api/diagnostics/check":
                return self._send_json(app.run_diagnostics_check())

            if path == "/api/diagnostics/sandbox":
                mode = str(body.get("mode") or "jsonl")
                text = str(body.get("text") or "")
                return self._send_json(app.run_sandbox_test(mode, text))

            if path == "/api/config":
                old_cfg = app.cfg_mgr.get()
                new_cfg = app.cfg_mgr.update(body)
                if (old_cfg["proxy_host"] != new_cfg["proxy_host"]
                        or old_cfg["proxy_port"] != new_cfg["proxy_port"]):
                    app.proxy.stop()
                    app.proxy.start()
                return self._send_json({"ok": True, "config": new_cfg})

            if path == "/api/config/reset":
                new_cfg = app.cfg_mgr.reset()
                return self._send_json({"ok": True, "config": new_cfg})

            if path == "/api/download/model":
                model_id = str(body.get("model_id") or "")
                mirror = app.cfg_mgr.get().get("download_mirror", "hf-mirror")
                ok, msg = app.downloads.start_model_download(model_id, mirror=mirror)
                return self._send_json({"ok": ok, "message": msg, "downloads": app.downloads.status()})

            if path == "/api/download/cancel":
                task_id = str(body.get("task_id") or "")
                ok = app.downloads.cancel(task_id)
                return self._send_json({"ok": ok, "downloads": app.downloads.status()})

            if path == "/api/rep_memory/clear":
                cnt = app.proxy.state.clear_rep_memory()
                return self._send_json({"ok": True, "cleared": cnt})

            if path == "/api/open_dir":
                kind = str(body.get("kind") or "models")
                target = RUNTIME_DIR if kind == "runtime" else MODELS_DIR
                target.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    try:
                        os.startfile(str(target))
                    except Exception:
                        pass
                return self._send_json({"ok": True, "path": str(target)})

            self.send_error(404, "Unknown API")

    return UIHandler


def main():
    no_browser = "--no-browser" in sys.argv
    app = RimTalkStudioApp()
    cfg = app.cfg_mgr.get()
    ui_host, ui_port = cfg["ui_host"], cfg["ui_port"]
    ui_url = f"http://{ui_host}:{ui_port}"

    # 若控制台已在运行，直接唤起界面，避免双开
    if _port_in_use(ui_host, ui_port):
        print(f"RimTalk 本地 AI 助手已在运行：{ui_url}")
        if not no_browser:
            _open_app_window(ui_url)
        return

    atexit.register(app.shutdown)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: sys.exit(0))
        except Exception:
            pass

    app.proxy.start()

    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer((ui_host, ui_port), _make_ui_handler(app))
    server.daemon_threads = True

    print(f"RimTalk 本地 AI 助手控制台：{ui_url}")
    print(f"RimTalk 专属 API 地址：http://{cfg['proxy_host']}:{cfg['proxy_port']}/v1")

    if not no_browser and cfg.get("auto_open_browser", True):
        threading.Timer(0.6, lambda: _open_app_window(ui_url)).start()

    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.shutdown()
        server.server_close()
        app.shutdown()


if __name__ == "__main__":
    main()
