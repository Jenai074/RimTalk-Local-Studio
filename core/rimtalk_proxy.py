# -*- coding: utf-8 -*-
"""
rimtalk_proxy.py —— 纯净 RimTalk 专属 OpenAI 兼容中转代理。
完整保留经过实机验证的 RimTalk 增强能力，彻底剥离其他游戏逻辑：
  1. 路径容错（修正重复 /chat/completions 与缺失 /v1）
  2. 话题火花池（24 条边缘世界精选切入点，自动避开袭击/战斗等紧急事件）
  3. 智能反重复引擎（剥离角色口癖 + 4-gram 覆盖率 + LCS + 开场白查重，撞车自动重发一次）
  4. 严格单行 JSONL 兜底（多行缩进 JSON / Markdown 代码块 / `名字: 台词` 自动转标准 JSONL）
  5. RimTalk-ExpandMemory 记忆总结/归档流水账智能折叠（保留关键事件与对话，显著提速）
  6. 心情词条防出戏修正（仅改 Memory: 行）
  7. 单人独白补齐 user 消息 & 思考档位（reasoning_effort / thinking）防冲突协调
"""

import http.client
import json
import random
import re
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_URGENT_PAT = re.compile(
    r"\b(?:combat|raid|attack|urgent|downed|bleeding|fire)\b|袭击|战斗|着火|倒地|流血|紧急",
    re.I,
)
_REP_OPENERS = (
    "早啊", "早上好", "早安", "你好", "嗨", "喂", "哟", "唉", "哎", "哼", "嗯",
    "哈", "是啊", "对啊", "没错", "啧", "嘶", "呜", "哇", "切", "嘁", "诶", "咦",
)
_REP_QUIRK_RE = re.compile(
    r"库库|哼咻|呼咻|本队员|包在我身上|嘿嘿|呵呵|嘻嘻|哈哈|凌晨[一二三四五六七八九十两\d]+点"
)
_MEM_ROUTINE_PAT = re.compile(
    r"^(?:制作|搬运|拆除|建造|清理|清扫|收获|种植|播种|割除|砍伐|开采|烹饪|屠宰|喂食|装填|整理|修复|研究|冥想|享用)"
)
_MEM_IMPORTANT_PAT = re.compile(
    r"对话参与者|袭击|战斗|受伤|感染|倒地|救援|死亡|发狂|发疯|商队|访客|求婚|结婚|分手|争吵|侮辱|任务|遗迹|逆重|机械族|授勋|突破|灵感"
)
_MOOD_MAP = (
    ("印象极度深刻的餐厅", "基地食堂非常气派"),
    ("印象非常深刻的餐厅", "基地食堂很气派"),
    ("印象深刻的餐厅", "基地食堂不错"),
    ("吃了精致食物", "吃了自家做的精致饭菜"),
    ("吃了奢侈食物", "吃了自家做的奢侈饭菜"),
    ("吃了简单食物", "吃了自家做的简单饭菜"),
)


def sse_content(raw: bytes) -> tuple:
    parts, meta = [], {}
    for line in raw.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except Exception:
            continue
        if not meta:
            meta = {"id": obj.get("id"), "model": obj.get("model"), "created": obj.get("created")}
        for ch in obj.get("choices") or []:
            delta = ch.get("delta") or {}
            if delta.get("content"):
                parts.append(delta["content"])
    return "".join(parts), meta


def sse_wrap(text: str, meta: dict) -> bytes:
    mid = (meta or {}).get("id") or "chatcmpl-rimtalk"
    created = (meta or {}).get("created") or int(time.time())
    model = (meta or {}).get("model") or "rimtalk-local"
    c1 = {
        "id": mid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}],
    }
    c2 = {
        "id": mid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    return (
        "data: " + json.dumps(c1, ensure_ascii=False) + "\n\n"
        "data: " + json.dumps(c2, ensure_ascii=False) + "\n\n"
        "data: [DONE]\n\n"
    ).encode("utf-8")


def _split_json_objects(s: str) -> list:
    objs, depth, start, in_str, esc = [], 0, None, False, False
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth:
                depth -= 1
                if depth == 0 and start is not None:
                    objs.append(s[start:i + 1])
                    start = None
    return objs


def compact_jsonl(text: str) -> str:
    if not text or not text.strip():
        return text
    t = text.strip()
    t = re.sub(r"^```[A-Za-z]*\s*", "", t)
    t = re.sub(r"\s*```\s*$", "", t)
    objs = _split_json_objects(t)
    if not objs:
        return text
    good = []
    for o in objs:
        try:
            j = json.loads(o)
        except Exception:
            return text
        if not isinstance(j, dict) or "name" not in j or "text" not in j:
            return text
        good.append(j)
    return "\n".join(json.dumps(j, ensure_ascii=False) for j in good)


def colon_to_jsonl(text: str, names, probe: str) -> str:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if not lines:
        return text
    objs = []
    for ln in lines:
        m = re.match(r"^([^:：\n]{1,24})[:：]\s*(\S.*)$", ln)
        if not m:
            return text
        nm, body = m.group(1).strip(), m.group(2).strip()
        if any(c in nm for c in '{}[]"\\'):
            return text
        if nm not in names and not (nm in probe and re.fullmatch(r"[\w\u4e00-\u9fa5]{2,12}", nm)):
            return text
        objs.append({"name": nm, "text": body})
    return "\n".join(json.dumps(o, ensure_ascii=False) for o in objs)


def compress_rim_memory_list(text: str) -> str:
    """折叠 RimTalk-ExpandMemory 记忆总结/归档中大量重复的机械劳作流水账。"""
    if not text or "记忆列表" not in text:
        return text
    m_start = re.search(r"记忆列表[ \t]*\r?\n", text)
    if not m_start:
        return text
    head = text[:m_start.end()]
    rest = text[m_start.end():]
    m_end = re.search(r"\r?\n\r?\n(?=要求|请提炼|总结要求|重点提炼)", rest)
    body = rest[:m_end.start()] if m_end else rest
    tail = rest[m_end.start():] if m_end else ""

    blocks = [b.strip() for b in re.split(r"(?:\r?\n){2,}", body) if b.strip()]
    if len(blocks) < 6:
        return text

    parsed = []
    routine_counts = {}
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        is_routine = False
        norm_act = ""
        if len(lines) == 2 and not _MEM_IMPORTANT_PAT.search(b):
            act = lines[1].rstrip("。.")
            if _MEM_ROUTINE_PAT.match(act) and len(act) <= 36:
                norm_act = re.sub(r"\s*[x×]\d+", "", act).strip()
                is_routine = True
                routine_counts[norm_act] = routine_counts.get(norm_act, 0) + 1
        parsed.append((b, is_routine, norm_act))

    repeated_keys = {k for k, cnt in routine_counts.items() if cnt >= 2}
    if not repeated_keys:
        return text

    kept = [b for b, is_r, norm_a in parsed if not (is_r and norm_a in repeated_keys)]
    summary_parts = [
        f"{k}(x{routine_counts[k]})"
        for k in sorted(repeated_keys, key=lambda x: -routine_counts[x])
    ]
    merged_line = "[重复日常劳作已合并] " + "、".join(summary_parts) + "。"
    new_body = ("\n\n".join(kept) + "\n\n" + merged_line) if kept else merged_line
    new_text = head + new_body + tail
    return new_text if len(new_text) < len(text) else text


def _ngrams(s: str, n: int = 4) -> set:
    s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s or "")
    if not s:
        return set()
    if len(s) < n:
        return {s}
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def _lcs(a: str, b: str) -> int:
    if not a or not b:
        return 0
    if len(a) > len(b):
        a, b = b, a
    prev = [0] * (len(b) + 1)
    best = 0
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _rep_lines(text: str) -> list:
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if isinstance(o, dict) and o.get("text"):
            out.append((str(o.get("name") or ""), str(o["text"])))
    return out


class RimTalkState:
    """保存中转的实时流量统计、近期反重复记忆库、火花历史与日志。"""

    def __init__(self, cfg_mgr):
        self.cfg_mgr = cfg_mgr
        self._lock = threading.RLock()
        self._recent_rep = []
        self._rep_last = 0.0
        self._spark_recent = []
        self._traces = deque(maxlen=80)
        self._logs = deque(maxlen=200)
        self._req_seq = 0
        self._in_flight = 0
        self._stats = {
            "total": 0,
            "ok": 0,
            "errors": 0,
            "anti_rep_hits": 0,
            "jsonl_fixes": 0,
            "saved_chars": 0,
            "avg_ms": 0,
            "avg_ttft_ms": 0,
        }
        self._dur_samples = deque(maxlen=40)
        self._ttft_samples = deque(maxlen=40)

    def log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        with self._lock:
            self._logs.append(f"[{ts}] {msg}")

    def get_logs(self, limit: int = 100) -> list:
        with self._lock:
            return list(self._logs)[-max(1, min(200, limit)):]

    def pick_spark(self, probe: str) -> str:
        cfg = self.cfg_mgr.get()
        if not cfg["rimtalk"].get("topic_spark", True) or _URGENT_PAT.search(probe or ""):
            return ""
        sparks = cfg.get("topic_sparks") or []
        if not sparks:
            return ""
        with self._lock:
            cands = [s for s in sparks if s not in self._spark_recent] or list(sparks)
            chosen = random.choice(cands)
            self._spark_recent.append(chosen)
            del self._spark_recent[:-8]
            return chosen

    def rep_remember(self, text: str) -> None:
        items = _rep_lines(text)
        if not items:
            return
        with self._lock:
            self._recent_rep.extend(items)
            del self._recent_rep[:-80]
            self._rep_last = time.time()

    def rep_check(self, text: str) -> list:
        rm = self.cfg_mgr.get()["rimtalk"]
        lookback = rm.get("rep_lookback", 25)
        spk_lookback = rm.get("rep_speaker_lookback", 8)
        rep_cover = rm.get("rep_cover", 0.38)
        rep_grams = rm.get("rep_grams", 5)
        rep_lcs = rm.get("rep_lcs", 12)

        now = time.time()
        with self._lock:
            if now - self._rep_last > 1800.0:
                self._recent_rep.clear()
            self._rep_last = now
            all_recent = list(self._recent_rep)

        recent = all_recent[-lookback:]
        bad = []
        for name, t in _rep_lines(text):
            hit = None
            same_spk = [o for n, o in all_recent if name and n == name][-spk_lookback:]
            recent_set = {x for _, x in recent}
            pool = [o for _, o in recent] + [o for o in same_spk if o not in recent_set]
            for old in pool:
                if self._looks_copied(t, old, rep_cover, rep_grams, rep_lcs):
                    hit = old
                    break
            if hit is None:
                for op in _REP_OPENERS:
                    if not t.startswith(op) or (op == "哼" and t.startswith("哼咻")):
                        continue
                    g_cnt = sum(1 for _, o in recent if o.startswith(op) and not (op == "哼" and o.startswith("哼咻")))
                    s_cnt = sum(1 for o in same_spk if o.startswith(op) and not (op == "哼" and o.startswith("哼咻")))
                    if g_cnt >= 2 or s_cnt >= 2:
                        hit = f"开场白「{op}」重复过多"
                        break
            if hit:
                bad.append((t, hit))
        return bad

    @staticmethod
    def _looks_copied(new: str, old: str, rep_cover: float, rep_grams: int, rep_lcs: int) -> bool:
        if not new or not old:
            return False
        if new == old:
            return True
        n_clean = _REP_QUIRK_RE.sub("", new)
        o_clean = _REP_QUIRK_RE.sub("", old)
        if len(n_clean) < 8 or len(o_clean) < 8:
            return False
        g1, g2 = _ngrams(n_clean), _ngrams(o_clean)
        if not g1 or not g2:
            return False
        shared = len(g1 & g2)
        cover = shared / float(min(len(g1), len(g2)))
        return cover >= rep_cover or shared >= rep_grams or _lcs(n_clean, o_clean) >= rep_lcs

    def get_rep_memory(self) -> list:
        with self._lock:
            return [{"name": n, "text": t} for n, t in self._recent_rep]

    def clear_rep_memory(self) -> int:
        with self._lock:
            cnt = len(self._recent_rep)
            self._recent_rep.clear()
            self._rep_last = 0.0
        self.log(f"已手动清空反重复记忆库（共 {cnt} 条）")
        return cnt

    def begin_req(self) -> int:
        with self._lock:
            self._req_seq += 1
            self._in_flight += 1
            return self._req_seq

    def end_req(self, trace: dict) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)
            self._traces.appendleft(trace)
            st = self._stats
            st["total"] += 1
            if trace.get("status") == 200 and not trace.get("error"):
                st["ok"] += 1
            else:
                st["errors"] += 1
            if trace.get("anti_rep_retried"):
                st["anti_rep_hits"] += 1
            if trace.get("jsonl_fixed"):
                st["jsonl_fixes"] += 1
            st["saved_chars"] += int(trace.get("saved_chars") or 0)
            dur = int(trace.get("duration_ms") or 0)
            ttft = int(trace.get("ttft_ms") or 0)
            if dur > 0:
                self._dur_samples.append(dur)
                st["avg_ms"] = int(sum(self._dur_samples) / len(self._dur_samples))
            if ttft > 0:
                self._ttft_samples.append(ttft)
                st["avg_ttft_ms"] = int(sum(self._ttft_samples) / len(self._ttft_samples))

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "in_flight": self._in_flight,
                "stats": dict(self._stats),
                "rep_count": len(self._recent_rep),
                "recent_traces": list(self._traces)[:30],
            }


def _make_handler(cfg_mgr, state: RimTalkState):
    class RimTalkProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _patch_request(self, body: bytes, trace: dict) -> tuple:
            try:
                data = json.loads(body.decode("utf-8"))
            except Exception:
                return body, set(), ""
            if not isinstance(data, dict):
                return body, set(), ""

            cfg = cfg_mgr.get()
            rm = cfg["rimtalk"]
            changed = []

            if cfg.get("override_model") and cfg.get("default_model_alias"):
                data["model"] = cfg["default_model_alias"]

            msgs = data.get("messages")
            if isinstance(msgs, list) and msgs and all(isinstance(m, dict) and m.get("role") == "system" for m in msgs):
                msgs.append({"role": "user", "content": "请开始。"})
                changed.append("补齐独白user")

            effort = rm.get("reasoning_effort", "none")
            data["reasoning_effort"] = effort
            if effort != "none" and "thinking" in data:
                data.pop("thinking", None)
                changed.append("移除冲突thinking")

            raw_txt = "\n".join(str(m.get("content") or "") for m in (msgs or []) if isinstance(m, dict))
            is_mem_summary = ("记忆总结" in raw_txt or "记忆归档" in raw_txt)

            if is_mem_summary and rm.get("compress_memory", True) and isinstance(msgs, list):
                before_len = 0
                after_len = 0
                for idx, m in enumerate(msgs):
                    if isinstance(m, dict) and isinstance(m.get("content"), str) and "记忆列表" in m["content"]:
                        orig = m["content"]
                        comp = compress_rim_memory_list(orig)
                        before_len += len(orig)
                        after_len += len(comp)
                        if comp != orig:
                            msgs[idx] = dict(m)
                            msgs[idx]["content"] = comp
                if after_len < before_len:
                    saved = before_len - after_len
                    trace["saved_chars"] = saved
                    changed.append(f"折叠流水账(-{saved}字)")

            target_temp = rm.get("summary_temperature", 0.35) if is_mem_summary else rm.get("temperature", 0.85)
            cur_t = data.get("temperature")
            if not isinstance(cur_t, (int, float)) or cur_t > target_temp:
                data["temperature"] = target_temp

            cap = rm.get("max_tokens", 1536) if effort == "none" else max(rm.get("max_tokens", 1536), rm.get("think_max_tokens", 4096))
            if not isinstance(data.get("max_tokens"), int) or data["max_tokens"] < cap:
                data["max_tokens"] = cap

            if rm.get("presence_penalty") and "presence_penalty" not in data:
                data["presence_penalty"] = rm["presence_penalty"]

            pawn_names = set()
            for m_nm in re.finditer(r"\[P\d+\]\s*\n+\s*([^\n(（]{1,24}?)\s*[（(]", raw_txt):
                nm = m_nm.group(1).strip()
                if nm:
                    pawn_names.add(nm)

            if rm.get("mood_fix", True) and isinstance(msgs, list):
                mood_fixed = False
                for idx, msg in enumerate(msgs):
                    if isinstance(msg, dict) and isinstance(msg.get("content"), str) and "Memory:" in msg["content"]:
                        lines = msg["content"].splitlines(True)
                        new_lines, touched = [], False
                        for ln in lines:
                            if "Memory:" in ln:
                                ln2 = ln
                                for old, new in _MOOD_MAP:
                                    ln2 = ln2.replace(old, new)
                                if ln2 != ln:
                                    touched = True
                                    ln = ln2
                            new_lines.append(ln)
                        if touched:
                            msgs[idx] = dict(msg)
                            msgs[idx]["content"] = "".join(new_lines)
                            mood_fixed = True
                if mood_fixed:
                    changed.append("心情防出戏")

            if isinstance(msgs, list) and msgs and not is_mem_summary:
                last = msgs[-1]
                if isinstance(last, dict) and isinstance(last.get("content"), str) and "JSONL_REMINDER" not in last["content"]:
                    msgs[-1] = dict(last)
                    spark = state.pick_spark(last["content"])
                    spark_line = (
                        "\n\n[TOPIC_SPARK] (可选灵感，非紧急且非玩家直接提问时可自然借题发挥，不必生搬硬套): " + spark
                    ) if spark else ""
                    msgs[-1]["content"] = (
                        last["content"].rstrip()
                        + spark_line
                        + "\n\n[JSONL_REMINDER] One JSON object per line, complete on that line. "
                          "No indentation, no line breaks inside an object, no ``` fences. "
                          "Each line starts with { and ends with }."
                    )
                    changed.append("格式兜底" + ("+话题火花" if spark else ""))

            trace["sub_type"] = "记忆总结" if is_mem_summary else "殖民者对话"
            trace["npc"] = "、".join(sorted(pawn_names)[:3]) or "殖民者"
            trace["patches"] = changed
            trace["model"] = str(data.get("model") or "")
            return json.dumps(data, ensure_ascii=False).encode("utf-8"), pawn_names, raw_txt

        def _anti_rep_retry(self, raw: bytes, body: bytes, path: str, pawn_names: set, probe: str) -> tuple:
            text, _ = sse_content(raw)
            flat = compact_jsonl(text)
            if flat == text:
                flat = colon_to_jsonl(text, pawn_names, probe)
            bad = state.rep_check(flat)
            if not bad:
                state.rep_remember(flat)
                return raw, False

            state.log(f"反重复触发：撞车 {len(bad)} 句（{bad[0][0][:24]}...），自动重写")
            try:
                req = json.loads(body.decode("utf-8"))
            except Exception:
                state.rep_remember(flat)
                return raw, False

            block = "\n".join(f"- {t}" for t, _ in bad)
            note = (
                "[ANTI_REPEAT] 下面这些说法刚刚已经说过了，换掉它们，不要换个句头就再说一遍：\n"
                + block
                + "\n换一个具体角度：手上的活、身体感觉、天气、数字、某件物品，或一段没人提过的往事。"
            )
            msgs = req.get("messages")
            if not isinstance(msgs, list):
                state.rep_remember(flat)
                return raw, False
            if msgs and isinstance(msgs[-1], dict) and msgs[-1].get("role") == "user" and isinstance(msgs[-1].get("content"), str):
                lc = msgs[-1]["content"]
                marker = "\n\n[JSONL_REMINDER]"
                idx = lc.find(marker)
                msgs[-1]["content"] = (lc[:idx].rstrip() + "\n\n" + note + lc[idx:]) if idx >= 0 else (lc.rstrip() + "\n\n" + note)
            else:
                msgs.append({"role": "user", "content": note})
            req["temperature"] = 0.85

            cfg = cfg_mgr.get()
            c2 = None
            try:
                b2 = json.dumps(req, ensure_ascii=False).encode("utf-8")
                hdrs = {
                    k: v for k, v in self.headers.items()
                    if k.lower() not in ("host", "connection", "content-length", "transfer-encoding")
                }
                hdrs["Content-Length"] = str(len(b2))
                c2 = http.client.HTTPConnection(cfg["engine_host"], cfg["engine_port"], timeout=300)
                c2.request("POST", path, body=b2, headers=hdrs)
                r2 = c2.getresponse()
                if r2.status != 200:
                    state.rep_remember(flat)
                    return raw, False
                chunks = []
                while True:
                    q = r2.read1(65536)
                    if not q:
                        break
                    chunks.append(q)
                raw2 = b"".join(chunks)
            except Exception:
                state.rep_remember(flat)
                return raw, False
            finally:
                if c2:
                    try:
                        c2.close()
                    except Exception:
                        pass

            t2, _ = sse_content(raw2)
            if not t2.strip():
                state.rep_remember(flat)
                return raw, False
            f2 = compact_jsonl(t2)
            if f2 == t2:
                f2 = colon_to_jsonl(t2, pawn_names, probe)
            bad2 = state.rep_check(f2)
            if bad2 and len(bad2) >= len(bad):
                state.rep_remember(flat)
                return raw, False
            state.rep_remember(f2)
            return raw2, True

        def _forward(self):
            t0 = time.perf_counter()
            req_id = state.begin_req()
            trace = {
                "id": req_id,
                "time": time.strftime("%H:%M:%S"),
                "method": self.command,
                "path": self.path,
                "sub_type": "API",
                "npc": "",
                "model": "",
                "status": 0,
                "ttft_ms": 0,
                "duration_ms": 0,
                "patches": [],
                "anti_rep_retried": False,
                "jsonl_fixed": False,
                "saved_chars": 0,
                "resp_preview": "",
                "error": "",
            }
            conn = None
            try:
                cl = int(self.headers.get("Content-Length") or "0")
                body = self.rfile.read(cl) if cl > 0 else b""
                pawn_names, probe = set(), ""

                path = self.path
                if "chat/completions" in path:
                    path = re.sub(r"/chat/completions(?:/+chat/completions)+", "/chat/completions", path)
                    path = re.sub(r"/v1/v1+", "/v1", path)
                    if re.fullmatch(r"/chat/completions/?", path):
                        path = "/v1/chat/completions"

                if self.command == "POST" and "chat/completions" in path and body:
                    body, pawn_names, probe = self._patch_request(body, trace)

                cfg = cfg_mgr.get()
                conn = http.client.HTTPConnection(cfg["engine_host"], cfg["engine_port"], timeout=600)
                hdrs = {
                    k: v for k, v in self.headers.items()
                    if k.lower() not in ("host", "connection", "content-length", "transfer-encoding")
                }
                if body or self.command in ("POST", "PUT", "PATCH"):
                    hdrs["Content-Length"] = str(len(body))
                    conn.request(self.command, path, body=body, headers=hdrs)
                else:
                    conn.request(self.command, path, headers=hdrs)

                resp = conn.getresponse()
                trace["status"] = resp.status
                self.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() in ("transfer-encoding", "connection", "content-length"):
                        continue
                    self.send_header(k, v)

                ctype = (resp.getheader("Content-Type", "") or "").lower()
                is_sse = resp.status == 200 and "event-stream" in ctype
                is_chunked = (resp.getheader("Transfer-Encoding", "").lower() == "chunked") or ("event-stream" in ctype)

                if is_chunked:
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    acc = []
                    got_first = False
                    while True:
                        buf = resp.read1(65536)
                        if not buf:
                            break
                        if not got_first:
                            trace["ttft_ms"] = int((time.perf_counter() - t0) * 1000)
                            got_first = True
                        acc.append(buf)
                    raw = b"".join(acc)
                    if is_sse and raw:
                        rm = cfg["rimtalk"]
                        if rm.get("anti_rep", True):
                            raw, retried = self._anti_rep_retry(raw, body, path, pawn_names, probe)
                            trace["anti_rep_retried"] = retried
                        if rm.get("compact_jsonl", True):
                            txt, meta = sse_content(raw)
                            flat = compact_jsonl(txt)
                            if flat == txt:
                                flat = colon_to_jsonl(txt, pawn_names, probe)
                            if flat != txt:
                                raw = sse_wrap(flat, meta)
                                trace["jsonl_fixed"] = True
                        txt_preview, _ = sse_content(raw)
                        trace["resp_preview"] = txt_preview[:1200]
                    if raw:
                        self.wfile.write(b"%X\r\n" % len(raw) + raw + b"\r\n")
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                else:
                    data = resp.read()
                    trace["ttft_ms"] = int((time.perf_counter() - t0) * 1000)
                    if resp.status == 200 and "chat/completions" in path:
                        try:
                            obj = json.loads(data.decode("utf-8", "replace"))
                            msg = ((obj.get("choices") or [{}])[0]).get("message") or {}
                            content = msg.get("content") or ""
                            if isinstance(content, str) and content.strip():
                                if cfg["rimtalk"].get("compact_jsonl", True):
                                    flat = compact_jsonl(content)
                                    if flat == content:
                                        flat = colon_to_jsonl(content, pawn_names, probe)
                                    if flat != content:
                                        msg["content"] = flat
                                        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                                        trace["jsonl_fixed"] = True
                                trace["resp_preview"] = msg["content"][:1200]
                        except Exception:
                            pass
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    self.wfile.flush()
            except Exception as exc:
                trace["status"] = 502
                trace["error"] = f"无法连接本地引擎：{exc}"
                state.log(trace["error"])
                try:
                    self.send_error(502, "Local engine unreachable")
                except Exception:
                    pass
            finally:
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                trace["duration_ms"] = int((time.perf_counter() - t0) * 1000)
                if self.path != "/favicon.ico":
                    state.end_req(trace)

        do_GET = _forward
        do_POST = _forward

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Content-Length", "0")
            self.end_headers()

    return RimTalkProxyHandler


class RimTalkProxyRuntime:
    """可动态启停、热切端口的 RimTalk 代理服务运行时。"""

    def __init__(self, cfg_mgr):
        self.cfg_mgr = cfg_mgr
        self.state = RimTalkState(cfg_mgr)
        self._lock = threading.Lock()
        self._server = None
        self._thread = None
        self._host = ""
        self._port = 0

    def start(self) -> tuple:
        cfg = self.cfg_mgr.get()
        host, port = cfg["proxy_host"], cfg["proxy_port"]
        with self._lock:
            if self._server is not None:
                return True, f"代理已在 http://{self._host}:{self._port} 运行"
            try:
                ThreadingHTTPServer.allow_reuse_address = True
                srv = ThreadingHTTPServer((host, port), _make_handler(self.cfg_mgr, self.state))
                srv.daemon_threads = True
            except Exception as exc:
                msg = f"代理端口 {port} 启动失败：{exc}"
                self.state.log(msg)
                return False, msg
            self._server = srv
            self._host = host
            self._port = port
            self._thread = threading.Thread(target=srv.serve_forever, daemon=True)
            self._thread.start()
        self.state.log(f"RimTalk 专属中转已启动：http://{host}:{port}/v1 -> {cfg['engine_host']}:{cfg['engine_port']}")
        return True, f"已启动于 http://{host}:{port}/v1"

    def stop(self) -> None:
        with self._lock:
            srv = self._server
            self._server = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
            self.state.log("RimTalk 中转服务已停止")

    def status(self) -> dict:
        with self._lock:
            running = self._server is not None
            host, port = self._host, self._port
        snap = self.state.snapshot()
        return {
            "running": running,
            "host": host,
            "port": port,
            "api_url": f"http://{host}:{port}/v1" if running else "",
            **snap,
        }

    def run_self_test(self) -> dict:
        """通过本地代理发一条标准 RimTalk 测试对话，验证全链路与 JSONL 输出。"""
        cfg = self.cfg_mgr.get()
        t0 = time.perf_counter()
        payload = {
            "model": cfg.get("default_model_alias") or "rimtalk-local",
            "stream": False,
            "max_tokens": 180,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are simulating RimWorld colonists.\n"
                        "[P1]\n阿强（厨师，乐观）\n[P2]\n小雨（射手，毒舌）\n"
                        "Output strict JSONL, one object per line: {\"name\": \"角色名\", \"text\": \"中文台词\"}."
                    ),
                },
                {
                    "role": "user",
                    "content": "START CONVERSATION: 两人刚打退一小波掠夺者，在食堂吃晚饭，聊两句。",
                },
            ],
        }
        conn = None
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            conn = http.client.HTTPConnection(cfg["proxy_host"], cfg["proxy_port"], timeout=60)
            conn.request(
                "POST",
                "/v1/chat/completions",
                body=body,
                headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
            )
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", "replace")
            elapsed = int((time.perf_counter() - t0) * 1000)
            if resp.status != 200:
                return {"ok": False, "elapsed_ms": elapsed, "error": f"HTTP {resp.status}: {raw[:300]}"}
            obj = json.loads(raw)
            content = (((obj.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
            return {"ok": True, "elapsed_ms": elapsed, "reply": content.strip()}
        except Exception as exc:
            return {"ok": False, "elapsed_ms": int((time.perf_counter() - t0) * 1000), "error": str(exc)}
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
