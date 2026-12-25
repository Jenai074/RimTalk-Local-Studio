# -*- coding: utf-8 -*-
"""
config.py —— 配置持久化、热更新与 RimTalk 默认预设管理。
所有路径优先使用相对于项目根目录的相对路径，确保打包分享给小白时开箱即用。
"""

import copy
import json
import threading
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "config.json"
MODELS_DIR = PROJECT_DIR / "models"
RUNTIME_DIR = PROJECT_DIR / "runtime"
LOGS_DIR = PROJECT_DIR / "logs"

DEFAULT_TOPIC_SPARKS = [
    "翻旧账或调侃同伴最近一次出糗、嘴硬或莽撞的小事",
    "接续之前立下的某个约定或计划，催促或打趣对方别放鸽子",
    "聊聊上次战斗/袭击后的余波：谁的枪法最狠、谁差点掉链子、防线哪儿还得补",
    "拿基地里某件传奇装备、奇特武器或奇怪设施开个玩笑",
    "聊聊吃的：馋某种硬菜、吐槽谁做饭太敷衍，或提议今晚加餐庆祝一下",
    "猜测地图上远古遗迹、奇异装置或路过商队背后的秘密与八卦",
    "顺口关心同伴的旧伤、睡没睡好或最近的情绪，别太煽情，自然带过",
    "结合自己的过去背景，随口抛一句来殖民地之前意想不到的旧事",
    "聊聊基地里的宠物、座狼幼崽或最近溜进基地闹事的野生动物",
    "打个无伤大雅的小赌，或故意用反话/冷幽默逗一下对方",
    "聊聊干完手头这阵活之后怎么摸鱼：台球、下棋、泡澡、发呆或找乐子",
    "吐槽基地生活里让人哭笑不得的小规矩或小习惯（比如谁乱放工具、冰箱像迷宫）",
    "聊聊天气、换季、冷热体感，或吐槽在恶劣天气下干活有多遭罪",
    "聊聊商队与交易：盘算下次商队路过最想淘什么稀罕零件或宝贝",
    "聊聊研究台的新科技、机控装置或殖民地越来越硬核的变化",
    "聊聊身体感觉：腰酸背痛、昨晚离谱的梦、犯困，或莫名精力过剩",
    "悄悄聊个脑洞：如果哪天真能离开这颗边缘星球，最想先干嘛",
    "夸对方最近某件事干得漂亮，或嘴硬地拐弯抹角表达佩服",
    "聊聊基地建设和房间布置：哪块地盘最舒服，或者谁的房间最讲究/最乱",
    "聊聊田里的长势、存粮、草药库存，顺带扯到过冬或下一轮袭击的打算",
    "提议忙完这轮一起去探个险、跑一趟远门，或者联手搞点大事",
    "分享一个刚琢磨出来的省力小窍门或奇怪的生活哲学",
    "聊聊周边派系或来访客人的趣闻，点评一下外头那些人的古怪脾气",
    "带点人情味地感慨一句在边缘星球一起撑过这么多天的默契",
]

_VALID_EFFORTS = {"none", "minimal", "low", "medium", "high"}
_VALID_TIERS = {"auto", "cpu_lite", "low_6g", "mid_8g", "high_12g", "ultra_24g"}
_VALID_ENGINE_MODES = {"auto", "strata", "llama_cpp", "external"}


def default_config() -> dict:
    return {
        "ui_host": "127.0.0.1",
        "ui_port": 18680,
        "proxy_host": "127.0.0.1",
        "proxy_port": 8081,
        "engine_host": "127.0.0.1",
        "engine_port": 18500,
        "engine_mode": "auto",
        "profile_tier": "auto",
        "selected_model": "",
        "strata_config_path": "",
        "default_model_alias": "rimtalk-local",
        "override_model": True,
        "download_mirror": "hf-mirror",
        "auto_open_browser": True,
        "rimtalk": {
            "reasoning_effort": "none",
            "temperature": 0.85,
            "summary_temperature": 0.35,
            "presence_penalty": 0.42,
            "max_tokens": 1536,
            "think_max_tokens": 4096,
            "topic_spark": True,
            "anti_rep": True,
            "rep_lookback": 25,
            "rep_speaker_lookback": 8,
            "rep_cover": 0.38,
            "rep_grams": 5,
            "rep_lcs": 12,
            "compact_jsonl": True,
            "mood_fix": True,
            "compress_memory": True,
        },
        "topic_sparks": list(DEFAULT_TOPIC_SPARKS),
    }


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    if not isinstance(override, dict):
        return out
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _clamp_int(val, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except Exception:
        return default


def _clamp_float(val, lo: float, hi: float, default: float) -> float:
    try:
        return round(max(lo, min(hi, float(val))), 3)
    except Exception:
        return default


def _clean_host(val, default: str = "127.0.0.1") -> str:
    s = str(val or "").strip()
    if not s or len(s) > 128 or any(c.isspace() for c in s):
        return default
    return s


def sanitize_config(raw: dict) -> dict:
    base = default_config()
    cfg = _deep_merge(base, raw if isinstance(raw, dict) else {})

    cfg["ui_host"] = _clean_host(cfg.get("ui_host"), "127.0.0.1")
    cfg["ui_port"] = _clamp_int(cfg.get("ui_port"), 1024, 65535, 18680)
    cfg["proxy_host"] = _clean_host(cfg.get("proxy_host"), "127.0.0.1")
    cfg["proxy_port"] = _clamp_int(cfg.get("proxy_port"), 1024, 65535, 8081)
    cfg["engine_host"] = _clean_host(cfg.get("engine_host"), "127.0.0.1")
    cfg["engine_port"] = _clamp_int(cfg.get("engine_port"), 1, 65535, 18500)

    em = str(cfg.get("engine_mode") or "auto").strip().lower()
    cfg["engine_mode"] = em if em in _VALID_ENGINE_MODES else "auto"

    tier = str(cfg.get("profile_tier") or "auto").strip().lower()
    cfg["profile_tier"] = tier if tier in _VALID_TIERS else "auto"

    cfg["selected_model"] = str(cfg.get("selected_model") or "").strip()
    cfg["strata_config_path"] = str(cfg.get("strata_config_path") or "").strip()
    cfg["default_model_alias"] = str(cfg.get("default_model_alias") or "rimtalk-local").strip()[:96]
    cfg["override_model"] = bool(cfg.get("override_model", True))
    cfg["download_mirror"] = "official" if cfg.get("download_mirror") == "official" else "hf-mirror"
    cfg["auto_open_browser"] = bool(cfg.get("auto_open_browser", True))

    rm = cfg.get("rimtalk") or {}
    effort = str(rm.get("reasoning_effort") or "none").strip().lower()
    cfg["rimtalk"] = {
        "reasoning_effort": effort if effort in _VALID_EFFORTS else "none",
        "temperature": _clamp_float(rm.get("temperature"), 0.0, 2.0, 0.85),
        "summary_temperature": _clamp_float(rm.get("summary_temperature"), 0.0, 2.0, 0.35),
        "presence_penalty": _clamp_float(rm.get("presence_penalty"), 0.0, 2.0, 0.42),
        "max_tokens": _clamp_int(rm.get("max_tokens"), 256, 8192, 1536),
        "think_max_tokens": _clamp_int(rm.get("think_max_tokens"), 512, 16384, 4096),
        "topic_spark": bool(rm.get("topic_spark", True)),
        "anti_rep": bool(rm.get("anti_rep", True)),
        "rep_lookback": _clamp_int(rm.get("rep_lookback"), 5, 80, 25),
        "rep_speaker_lookback": _clamp_int(rm.get("rep_speaker_lookback"), 2, 30, 8),
        "rep_cover": _clamp_float(rm.get("rep_cover"), 0.15, 0.95, 0.38),
        "rep_grams": _clamp_int(rm.get("rep_grams"), 2, 20, 5),
        "rep_lcs": _clamp_int(rm.get("rep_lcs"), 4, 40, 12),
        "compact_jsonl": bool(rm.get("compact_jsonl", True)),
        "mood_fix": bool(rm.get("mood_fix", True)),
        "compress_memory": bool(rm.get("compress_memory", True)),
    }

    sparks = cfg.get("topic_sparks")
    if isinstance(sparks, list):
        cleaned = [str(s).strip()[:120] for s in sparks if str(s).strip()]
        cfg["topic_sparks"] = cleaned[:60] if cleaned else list(DEFAULT_TOPIC_SPARKS)
    else:
        cfg["topic_sparks"] = list(DEFAULT_TOPIC_SPARKS)

    return cfg


class ConfigManager:
    """线程安全的配置读写与变更通知器。"""

    def __init__(self, path: Path = CONFIG_PATH):
        self.path = path
        self._lock = threading.RLock()
        self._listeners = []
        self._cfg = self._load()

    def _load(self) -> dict:
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                return sanitize_config(raw)
            except Exception:
                pass
        cfg = default_config()
        self._save_unlocked(cfg)
        return cfg

    def _save_unlocked(self, cfg: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def get(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._cfg)

    def update(self, patch: dict) -> dict:
        with self._lock:
            merged = _deep_merge(self._cfg, patch if isinstance(patch, dict) else {})
            self._cfg = sanitize_config(merged)
            self._save_unlocked(self._cfg)
            snap = copy.deepcopy(self._cfg)
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(snap)
            except Exception:
                pass
        return snap

    def reset(self) -> dict:
        with self._lock:
            self._cfg = default_config()
            self._save_unlocked(self._cfg)
            snap = copy.deepcopy(self._cfg)
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(snap)
            except Exception:
                pass
        return snap

    def subscribe(self, fn) -> None:
        with self._lock:
            self._listeners.append(fn)
