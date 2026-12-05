#!/usr/bin/env python3
"""統計 Claude Code session 的 token 花在哪些「行為」上（讀檔、Bash、瀏覽器、MCP、子 agent…）。

資料來源：~/.claude/projects/<專案>/<session>.jsonl（本機 transcript，不外送）。

用法：
  token_usage.py                 # 目前目錄對應專案中最近異動的 session（通常就是正在跑的這個）
  token_usage.py <session_id>    # 指定 session（任何專案）
  token_usage.py <path.jsonl>    # 指定檔案
  token_usage.py --days 7        # 跨 session：近 N 天所有專案彙總（只出行為排行）
  選項：--top N（明細列數，預設 10）

計價權重（相對未快取輸入 1）與 prompt-toc 相同：cache 讀 0.1、cache 寫 1.25（1 小時 TTL 為 2）、輸出 5。
所以「加權 token」可以直接比較誰比較貴；不同模型單價不同，跨模型比較只看相對大小。

歸因方式（每一次 API 呼叫）：
  - 新寫入快取的 token（＝這次新加進上下文的東西）：按估算大小分給上一次呼叫之後新進來的
    內容——工具結果歸給該工具、使用者訊息歸「使用者訊息/附件」。寫入量遠大於新內容時，
    多出來的歸「快取失效重建」（cache 過期、compact、切模型都會這樣）。
  - 輸出 token：這次呼叫有下工具就歸給該工具（指令本身），沒有就歸「回覆文字/思考」。
  - 快取讀取：每次呼叫都要重讀整段對話，歸「上下文重讀」——對話越長每輪越貴的那部分。
"""
import glob
import json
import os
import re
import sys
import time
from collections import defaultdict

READ, WRITE_5M, WRITE_1H, OUT = 0.1, 1.25, 2.0, 5.0
CONFIG_ATTACHMENTS = {"output_style", "model"}  # 代表系統提示變了的 attachment
IMAGE_EST = 1600  # 一張圖約略 token，只用來分攤比例
BASE = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")

CTX_REREAD = "上下文重讀"
REPLY = "回覆文字/思考"
USER = "使用者訊息/附件"
REBUILD = "快取失效重建"


def est_tokens(content):
    """tool_result / user content 的估算 token（文字 4 字元 ≈ 1 token，中文偏多但只用於比例）。"""
    if isinstance(content, str):
        return max(1, len(content) // 4)
    if isinstance(content, list):
        n = 0
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "image":
                n += IMAGE_EST
            elif b.get("type") == "text":
                n += len(b.get("text", "")) // 4
            elif b.get("type") == "tool_result":
                n += est_tokens(b.get("content"))
            else:
                n += len(json.dumps(b, ensure_ascii=False)) // 4
        return max(1, n)
    return 1


def label(name, inp):
    """工具名稱 → 行為分類；Bash 再細分到指令開頭，MCP 拆成 server/tool。"""
    if name.startswith("mcp__"):
        parts = name.split("__")
        server = parts[1] if len(parts) > 1 else "?"
        tool = parts[2] if len(parts) > 2 else ""
        server = server.replace("claude_ai_", "")
        return "MCP " + server, tool
    if name == "Bash":
        return "Bash", command_head(str((inp or {}).get("command") or "")) or "?"
    return name, ""


# 與 prompt-toc scan.py 的 command_head 同一份邏輯（兩個插件各自獨立，改一邊記得同步另一邊）
# a segment that only sets up the shell (cd, export, a bare assignment) names nothing; a prefix runs the next word
SETUP = {"cd", "pushd", "popd", "export", "set", "unset", "source", ".", "local", "true", ":", "shopt", "trap", "[", "[[", "test"}
PREFIX = {"sudo", "time", "env", "nohup", "exec", "command", "builtin", "do", "then", "else", "elif", "!"}
# a loop or condition's header names nothing (for f in …; while read …): the body after do/then does
KEYWORD = {"for", "while", "until", "if", "case", "select", "done", "fi", "esac", "}"}


# split a shell command at ; && || | & and newlines outside quotes, $( ) and backticks
def segments(cmd):
    out, cur, depth, quote, i = [], [], 0, "", 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            if c == "\\" and quote != "'" and i + 1 < len(cmd):
                cur.append(cmd[i:i + 2])
                i += 2
                continue
            if c == quote:
                quote = ""
        elif c in "'\"`":
            quote = c
        elif c == "(" :
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and c in ";|&\n":
            out.append("".join(cur))
            cur = []
            while i + 1 < len(cmd) and cmd[i + 1] in "|&":
                i += 1
            i += 1
            continue
        cur.append(c)
        i += 1
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


# the length of the shell word at the start of text: quotes and $( ) stay inside it
def word_end(text):
    depth, quote = 0, ""
    for i, c in enumerate(text):
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"`":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and c.isspace():
            return i
    return len(text)


# the program a Bash call runs: past cd/export/assignment-only segments, leading VAR=... and sudo/env/time prefixes
def command_head(cmd):
    for seg in segments(cmd):
        # a subshell or group: its own first program
        if seg[0] in "({":
            inner = command_head(seg.strip("(){} ;"))
            if inner:
                return inner
            continue
        rest, takes = seg, False
        while rest:
            if rest.startswith("#"):
                rest = ""
                break
            if re.match(r"[A-Za-z_][A-Za-z0-9_]*=", rest):
                rest = rest[word_end(rest):].lstrip()
                continue
            n = word_end(rest)
            word = rest[:n].strip("'\"")
            # past a prefix: its options, and the value of sudo -u / -g
            if word in PREFIX or (rest is not seg and (word.startswith("-") or takes)):
                takes = word in ("-u", "-g")
                rest = rest[n:].lstrip()
                continue
            if word in SETUP or word in KEYWORD or not word or word.startswith(("$(", "(", "{")):
                rest = ""
                break
            return os.path.basename(word)
    return ""


def detail_of(name, inp):
    inp = inp or {}
    for k in ("description", "file_path", "pattern", "query", "url", "command", "chat_id", "slug", "prompt"):
        v = inp.get(k)
        if v:
            return str(v).replace("\n", " ")[:60]
    return ""


class Acc:
    def __init__(self):
        self.by_cat = defaultdict(float)
        self.by_sub = defaultdict(float)  # (cat, sub) → cost
        self.items = []  # (cost, cat, detail)
        self.by_prompt = []  # [prompt_text, cost, {cat: cost}]
        self.total = 0.0
        self.calls = 0
        self.raw = defaultdict(int)
        self.by_model = defaultdict(float)  # model → 加權（只算主 transcript 或子 agent 自己的呼叫）
        self.first_ts = None
        self.last_ts = None

    def add(self, cat, cost, sub="", prompt=None):
        if cost <= 0:
            return
        self.by_cat[cat] += cost
        if sub:
            self.by_sub[(cat, sub)] += cost
        self.total += cost
        if prompt is not None:
            prompt[1] += cost
            prompt[2][cat] += cost


def is_person_prompt(o):
    if o.get("type") != "user" or o.get("isMeta") or o.get("isCompactSummary"):
        return False
    c = o.get("message", {}).get("content")
    if isinstance(c, list) and c and all(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return False
    text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in (c or []) if isinstance(b, dict))
    if re.match(r"^\s*<(local-command|task-notification|system-reminder|bash-stdout)", text or ""):
        return False
    return True


def prompt_text(o):
    c = o.get("message", {}).get("content")
    text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in (c or []) if isinstance(b, dict))
    m = re.search(r"<command-name>(.*?)</command-name>.*?(?:<command-args>(.*?)</command-args>)?", text or "", re.S)
    if m:
        text = (m.group(1) + " " + (m.group(2) or "")).strip()
    if not (text or "").strip() and isinstance(c, list):
        text = "[Image]"
    return re.sub(r"\s+", " ", text or "").strip()[:40]


def analyze(path, acc, track_prompts=True, prefix=""):
    """掃一個 transcript，把每次 API 呼叫的花費歸到行為。回傳 (tool_use_id → 子 agent 用的標籤)。"""
    recs = []
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                recs.append(json.loads(line))
            except ValueError:
                continue

    tool_meta = {}  # tool_use_id → (cat, sub, detail)
    pending = []  # [(cat, sub, detail, est)] 上一次呼叫後新進上下文的東西
    calls = {}  # message.id → {"usage":..., "tools":[(cat,sub,detail)], "order":i, "pending":[...], "prompt":p}
    order = []
    cur_prompt = None
    last_out = 0
    prev_ts = None
    prev_model = None
    prev_ctx = 0
    config_seen = False

    for o in recs:
        t = o.get("type")
        ts = o.get("timestamp")
        if ts and t in ("user", "assistant"):
            acc.first_ts = min(acc.first_ts or ts, ts)
            acc.last_ts = max(acc.last_ts or ts, ts)
        if t == "user":
            c = o.get("message", {}).get("content")
            if is_person_prompt(o):
                if track_prompts:
                    cur_prompt = [prompt_text(o), 0.0, defaultdict(float)]
                    acc.by_prompt.append(cur_prompt)
                pending.append((USER, "", prompt_text(o), est_tokens(c)))
            elif isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        cat, sub, det = tool_meta.get(b.get("tool_use_id"), ("未知工具", "", ""))
                        pending.append((cat, sub, det, est_tokens(b.get("content"))))
                    elif isinstance(b, dict):
                        pending.append((USER, "", "附件", est_tokens([b])))
            else:
                pending.append((USER, "", "系統附加", est_tokens(c)))
        elif t == "attachment":
            a = o.get("attachment") or {}
            # 改了 output style／模型設定：系統提示跟著變，下一次呼叫快取整包重寫
            if a.get("type") in CONFIG_ATTACHMENTS:
                config_seen = True
            pending.append((USER, "", "附件:" + str(a.get("type", "")), est_tokens(json.dumps(a, ensure_ascii=False))))
        elif t == "assistant":
            m = o.get("message", {})
            mid = m.get("id") or o.get("uuid")
            if mid not in calls:
                calls[mid] = {"usage": None, "tools": [], "pending": pending, "prompt": cur_prompt,
                              "ts": o.get("timestamp"), "model": m.get("model"), "config": config_seen}
                config_seen = False
                order.append(mid)
                pending = []
            call = calls[mid]
            if m.get("usage"):
                call["usage"] = m["usage"]
            for b in m.get("content", []) or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    cat, sub = label(b.get("name", "?"), b.get("input"))
                    det = detail_of(b.get("name", ""), b.get("input"))
                    tool_meta[b.get("id")] = (cat, sub, det)
                    call["tools"].append((cat, sub, det))

    for mid in order:
        call = calls[mid]
        u = call["usage"]
        if not u:
            continue
        acc.calls += 1
        acc.by_model[call.get("model") or "?"] += weighted(u)
        p = call["prompt"] if track_prompts else None
        fresh = u.get("input_tokens") or 0
        rd = u.get("cache_read_input_tokens") or 0
        wr = u.get("cache_creation_input_tokens") or 0
        out = u.get("output_tokens") or 0
        cc = u.get("cache_creation") or {}
        w1h = cc.get("ephemeral_1h_input_tokens") or 0
        w5m = cc.get("ephemeral_5m_input_tokens") or 0
        if w1h + w5m == 0:
            w5m = wr
        for k, v in (("in", fresh), ("cache_read", rd), ("cache_write", wr), ("out", out)):
            acc.raw[k] += v

        acc.add(prefix + CTX_REREAD if prefix else CTX_REREAD, rd * READ, prompt=p)

        # 新進上下文：寫入 + 未快取輸入，分給 pending
        new_cost = w1h * WRITE_1H + w5m * WRITE_5M + fresh
        new_tok = wr + fresh
        items = call["pending"]
        est = sum(x[3] for x in items) + last_out
        rebuild_tok = 0
        ctx = fresh + rd + wr
        # 上一次的上下文整段從快取讀回來＝沒有重建，寫入多只是新內容比估算大（圖片、PDF、大結果），照比例分給新內容
        hit = prev_ctx and rd >= prev_ctx * 0.9
        if new_tok > est * 1.5 + 5000 and not hit:
            rebuild_tok = new_tok - (est + 2000)
        unit = new_cost / new_tok if new_tok else 0
        ts = parse_ts(call.get("ts"))
        if rebuild_tok > 0:
            cause = rebuild_cause(call, prev_ts, prev_model, ts, shrunk=bool(prev_ctx) and ctx < prev_ctx / 2)
            acc.add(prefix + REBUILD if prefix else REBUILD, rebuild_tok * unit, cause, prompt=p)
        prev_ts, prev_model, prev_ctx = ts or prev_ts, call.get("model") or prev_model, ctx
        rest = (new_tok - rebuild_tok) * unit
        denom = sum(x[3] for x in items) + last_out
        if denom > 0 and rest > 0:
            if last_out:
                acc.add(prefix + REPLY if prefix else REPLY, rest * last_out / denom, prompt=p)
            for cat, sub, det, e in items:
                c = rest * e / denom
                acc.add(prefix + cat if prefix else cat, c, sub, prompt=p)
                if cat != USER:
                    acc.items.append((c, prefix + cat, (sub + " " if sub else "") + det))
        elif rest > 0:
            acc.add(prefix + USER if prefix else USER, rest, prompt=p)

        # 輸出
        oc = out * OUT
        if call["tools"]:
            share = oc / len(call["tools"])
            for cat, sub, det in call["tools"]:
                acc.add(prefix + cat if prefix else cat, share, sub, prompt=p)
        else:
            acc.add(prefix + REPLY if prefix else REPLY, oc, prompt=p)
        last_out = out


def parse_ts(s):
    if not s:
        return None
    try:
        return time.mktime(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def rebuild_cause(call, prev_ts, prev_model, ts, shrunk=False):
    if prev_ts is None:
        return "開場"
    if shrunk:
        return "compact"
    if prev_model and call.get("model") and call["model"] != prev_model:
        return "切模型"
    if prev_ts and ts and ts - prev_ts > 300:
        return "閒置超過 TTL"
    if call.get("config"):
        return "改設定"
    return "其他"


def subagents(path):
    d = path[: -len(".jsonl")]
    res = []
    for f in sorted(glob.glob(os.path.join(d, "subagents", "agent-*.jsonl"))):
        meta = {}
        try:
            meta = json.load(open(f[: -len(".jsonl")] + ".meta.json", encoding="utf-8"))
        except (OSError, ValueError):
            pass
        res.append((f, meta))
    return res


def local_time(iso):
    """transcript 的 UTC 時間 → 本機 MM-DD HH:MM。"""
    t = parse_ts(iso)
    return time.strftime("%m-%d %H:%M", time.localtime(t - time.timezone)) if t else "?"


def pct(x, tot):
    return f"{x / tot * 100:5.1f}%" if tot else "   -"


def fmt_k(n):
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.0f}K" if n >= 1e3 else str(int(n))


def report_session(path, top):
    acc = Acc()
    analyze(path, acc)
    subs = []
    for f, meta in subagents(path):
        sa = Acc()
        analyze(f, sa, track_prompts=False)
        name = "子 agent: " + (meta.get("description") or os.path.basename(f))
        subs.append((name, meta.get("model", ""), sa))
        acc.add(name, sa.total)
        # 子 agent 的花費也算回發起它的那則 prompt：用 toolUseId 找不到時就不分配
    grand = acc.total
    sid = os.path.basename(path)[: -len(".jsonl")]
    info = summarize(path, with_cost=False)
    title = info["custom"] or info["ai"] or info["first"] or ""
    print(f"# Token 花費分析 · session {sid[:8]}" + (f" · {title}" if title else ""))
    print()
    print(f"- 檔案：`{path}`")
    if acc.first_ts:
        print(f"- 期間：{local_time(acc.first_ts)} → {local_time(acc.last_ts)} · {info['prompts']} 輪 prompt")
    print(f"- API 呼叫 {acc.calls} 次 · 加權 token 合計 {fmt_k(grand)}（cache 讀 0.1／寫 1.25~2／輸出 5）")
    print(f"- 原始 token：輸入 {fmt_k(acc.raw['in'])} · cache 讀 {fmt_k(acc.raw['cache_read'])} · "
          f"cache 寫 {fmt_k(acc.raw['cache_write'])} · 輸出 {fmt_k(acc.raw['out'])}")
    switched = len([k for k, v in acc.by_model.items() if v > 0]) > 1
    models = {k: v for k, v in acc.by_model.items() if v > 0}
    for _, _, sa in subs:
        for k, v in sa.by_model.items():
            models[k] = models.get(k, 0) + v
    if len(models) > 1:
        print("- 模型：" + "、".join(f"{k} {pct(v, grand).strip()}" for k, v in sorted(models.items(), key=lambda x: -x[1]))
              + "（" + "；".join(filter(None, ("含子 agent" if subs else "",
                                               "主對話中途切過模型，切換時快取會整包重建" if switched else ""))) + "）")
    elif models:
        print(f"- 模型：{next(iter(models))}")
    print()
    print("## 依行為")
    print()
    print("| 占比 | 加權 | 行為 | 細項（前 3） |")
    print("|---:|---:|---|---|")
    for cat, c in sorted(acc.by_cat.items(), key=lambda x: -x[1]):
        subs_of = sorted(((s, v) for (k, s), v in acc.by_sub.items() if k == cat), key=lambda x: -x[1])[:3]
        sub_txt = "、".join(f"{s} {pct(v, grand).strip()}" for s, v in subs_of)
        print(f"| {pct(c, grand)} | {fmt_k(c)} | {cat} | {sub_txt} |")
    print()
    print(f"## 最貴的單次工具結果（前 {top}）")
    print()
    print("| 占比 | 行為 | 內容 |")
    print("|---:|---|---|")
    for c, cat, det in sorted(acc.items, key=lambda x: -x[0])[:top]:
        print(f"| {pct(c, grand)} | {cat} | {det.replace('|', '/')} |")
    print()
    print(f"## 依 prompt（前 {top}）")
    print()
    print("| 占比 | prompt | 主要花在 |")
    print("|---:|---|---|")
    for text, c, cats in sorted(acc.by_prompt, key=lambda x: -x[1])[:top]:
        main = "、".join(f"{k} {pct(v, c).strip()}" for k, v in sorted(cats.items(), key=lambda x: -x[1])[:2])
        print(f"| {pct(c, grand)} | {text.replace('|', '/')} | {main} |")
    print()
    print("註：子 agent 的花費只計入「依行為」，不分攤到 prompt。")
    if subs:
        print()
        print("## 子 agent")
        print()
        print("| 占比 | agent | 模型 | 主要花在 |")
        print("|---:|---|---|---|")
        for name, model, sa in sorted(subs, key=lambda x: -x[2].total):
            main = "、".join(f"{k} {pct(v, sa.total).strip()}" for k, v in sorted(sa.by_cat.items(), key=lambda x: -x[1])[:3])
            print(f"| {pct(sa.total, grand)} | {name[len('子 agent: '):]} | {model} | {main} |")
    print()
    print("讀法：「上下文重讀」高＝對話太長，考慮 /compact 或開新 session；"
          "某工具的結果占比高＝那類輸出太大（讀整檔、大量 log、截圖），可改用範圍讀取或請子 agent 摘要；"
          "「快取失效重建」高＝閒置超過 cache TTL、compact 或切模型造成整包重寫。")


def report_days(days, top):
    cutoff = time.time() - days * 86400
    files = [f for f in glob.glob(os.path.join(BASE, "projects", "*", "*.jsonl")) if os.path.getmtime(f) >= cutoff]
    acc = Acc()
    per = []  # (加權, path)
    for f in files:
        before = acc.total
        analyze(f, acc, track_prompts=False)
        for sf, _ in subagents(f):
            analyze(sf, acc, track_prompts=False, prefix="")
        per.append((acc.total - before, f))
    grand = acc.total
    print(f"# Token 花費分析 · 近 {days} 天 {len(files)} 個 session（含子 agent）")
    print()
    print(f"- API 呼叫 {acc.calls} 次 · 加權 token 合計 {fmt_k(grand)}")
    print()
    print("| 占比 | 加權 | 行為 | 細項（前 3） |")
    print("|---:|---:|---|---|")
    for cat, c in sorted(acc.by_cat.items(), key=lambda x: -x[1])[: max(top, 15)]:
        subs_of = sorted(((s, v) for (k, s), v in acc.by_sub.items() if k == cat), key=lambda x: -x[1])[:3]
        sub_txt = "、".join(f"{s} {pct(v, grand).strip()}" for s, v in subs_of)
        print(f"| {pct(c, grand)} | {fmt_k(c)} | {cat} | {sub_txt} |")
    print()
    print(f"## 最貴的 session（前 {top}）")
    print()
    print("| 占比 | 加權 | ID | 最後活動 | 標題 |")
    print("|---:|---:|---|---|---|")
    for c, f in sorted(per, key=lambda x: -x[0])[:top]:
        info = summarize(f, with_cost=False)
        title = (info["custom"] or info["ai"] or info["first"] or "").replace("|", "/")
        when = time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(f)))
        print(f"| {pct(c, grand)} | {fmt_k(c)} | {os.path.basename(f)[:8]} | {when} | {title[:30]} |")
    print()
    print("註：跨模型合計只看相對大小（各模型單價不同）。要看某個 session 的細節：token_usage.py <ID>")


def weighted(u):
    """一次 API 呼叫的加權 token（權重同 analyze）。"""
    cc = u.get("cache_creation") or {}
    w1h = cc.get("ephemeral_1h_input_tokens") or 0
    w5m = cc.get("ephemeral_5m_input_tokens") or 0
    if w1h + w5m == 0:
        w5m = u.get("cache_creation_input_tokens") or 0
    return ((u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) * READ
            + w5m * WRITE_5M + w1h * WRITE_1H + (u.get("output_tokens") or 0) * OUT)


def summarize(path, with_cost=True):
    """清單用的輕量掃描：標題、第一句 prompt、輪數、加權花費（含子 agent）、專案目錄。
    with_cost=False 只讀標題與 prompt（關鍵字篩選先用它，符合的才算花費）。"""
    info = {"custom": None, "ai": None, "first": None, "prompts": 0, "cwd": None, "cost": 0.0}
    usage = {}
    for f in [path] + ([sf for sf, _ in subagents(path)] if with_cost else []):
        main = f == path
        try:
            fh = open(f, encoding="utf-8")
        except OSError:
            continue
        with fh:
            for line in fh:
                # 先用字串過濾，大檔才不用每行都 json 解析
                if not ((with_cost and '"usage"' in line) or (main and ('"user"' in line or "-title" in line))):
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                t = o.get("type")
                if t == "assistant":
                    m = o.get("message") or {}
                    if m.get("usage"):
                        usage[(f, m.get("id") or id(o))] = m["usage"]
                elif not main:
                    continue
                elif t == "custom-title":
                    info["custom"] = o.get("customTitle") or info["custom"]
                elif t == "ai-title":
                    info["ai"] = o.get("aiTitle") or info["ai"]
                elif t == "user":
                    info["cwd"] = info["cwd"] or o.get("cwd")
                    if is_person_prompt(o):
                        info["prompts"] += 1
                        text = prompt_text(o)
                        # 第一句優先取真正打的字，/clear 這類指令只在沒別的時候用
                        if info["first"] is None or (info["first"].startswith("/") and not text.startswith("/")):
                            info["first"] = text
    info["cost"] = sum(weighted(u) for u in usage.values())
    return info


def list_sessions(n, keyword=None):
    """最近的 session 清單，讓使用者挑要分析哪一個。"""
    current = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    home = os.path.expanduser("~")
    rows = [(f, summarize(f), title) for f, _, title in recent_sessions(n, keyword)]
    if not rows:
        sys.exit("找不到符合的 session")
    print(f"# 最近的 session{f'（含「{keyword}」）' if keyword else ''}")
    print()
    print("| # | ID | 最後活動 | 輪數 | 加權 | 標題 | 第一句 | 目錄 |")
    print("|---:|---|---|---:|---:|---|---|---|")
    for i, (f, info, title) in enumerate(rows, 1):
        sid = os.path.basename(f)[:-len(".jsonl")]
        mark = "＊" if sid == current else ""
        when = time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(f)))
        cwd = (info["cwd"] or "").replace(home, "~", 1)
        first = info["first"] if info["first"] != title else ""
        print(f"| {i} | {mark}{sid[:8]} | {when} | {info['prompts']} | {fmt_k(info['cost'])} | {title[:30]} | {(first or '')[:30]} | {cwd} |")
    print()
    print("＊＝目前這個 session。標題取 /rename 的名稱，沒有就用 Claude 自動產的標題。要分析某一個：token_usage.py <ID>")


def recent_sessions(n, keyword=None, current=""):
    """最近有 prompt 的 session：[(path, info, title)]，--list 與用編號挑選共用。"""
    files = sorted(glob.glob(os.path.join(BASE, "projects", "*", "*.jsonl")), key=os.path.getmtime, reverse=True)
    rows = []
    for f in files:
        info = summarize(f, with_cost=False)
        if not info["prompts"]:
            continue
        title = info["custom"] or info["ai"] or info["first"] or ""
        if keyword and keyword.lower() not in " ".join(filter(None, (title, info["first"]))).lower():
            continue
        rows.append((f, info, title))
        if len(rows) >= n:
            break
    return rows


def resolve(arg):
    if arg and arg.endswith(".jsonl") and os.path.exists(arg):
        return arg
    # 「看第 3 個」：--list 表格的編號（1～99；session ID 是 8 碼 hex，不會跟一兩位數搞混）
    if arg and re.fullmatch(r"#?\d{1,2}", arg):
        rows = recent_sessions(int(arg.lstrip("#")))
        return rows[int(arg.lstrip("#")) - 1][0] if len(rows) >= int(arg.lstrip("#")) > 0 else None
    if arg:
        hits = glob.glob(os.path.join(BASE, "projects", "*", arg + "*.jsonl"))
        return max(hits, key=os.path.getmtime) if hits else None
    # run from a Claude Code Bash call: the session that ran it, even with several sessions open at once
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if sid:
        hits = glob.glob(os.path.join(BASE, "projects", "*", sid + ".jsonl"))
        if hits:
            return hits[0]
    proj = os.path.join(BASE, "projects", re.sub(r"[^A-Za-z0-9]", "-", os.getcwd()))
    hits = glob.glob(os.path.join(proj, "*.jsonl")) or glob.glob(os.path.join(BASE, "projects", "*", "*.jsonl"))
    return max(hits, key=os.path.getmtime) if hits else None


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print("用法：token_usage.py [SESSION_ID 前綴 | transcript.jsonl] [--top N]\n      token_usage.py --days N [--top N]\n      token_usage.py --list [N] [關鍵字]   # 最近 N 個 session（預設 15），可用關鍵字篩標題／第一句\n      token_usage.py 3                    # --list 表格的第 3 個（也可寫 #3）\n不帶參數＝執行它的 Claude Code session（CLAUDE_CODE_SESSION_ID），否則取最近修改的 transcript")
        return 0
    if args and args[0] == "--list":
        rest = args[1:]
        n = int(rest.pop(0)) if rest and rest[0].isdigit() else 15
        list_sessions(n, " ".join(rest) or None)
        return 0
    top = 10
    if "--top" in args:
        i = args.index("--top")
        top = int(args[i + 1])
        del args[i : i + 2]
    if "--days" in args:
        i = args.index("--days")
        report_days(float(args[i + 1]), top)
        return 0
    path = resolve(args[0] if args else None)
    if not path:
        sys.exit("找不到 session transcript")
    report_session(path, top)
    return 0


if __name__ == "__main__":
    sys.exit(main())
