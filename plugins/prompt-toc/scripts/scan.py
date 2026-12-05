#!/usr/bin/env python3
"""Print a session transcript's prompt-toc rows as JSON: [[uuid, kind, text, iso], ...] in transcript order.

kind 'prompt': what the person typed (prompt, slash command echo, mid-turn message), raw text.
kind 'reply': an assistant text row reduced to its heading and fence lines, or its start when it has no heading
(register.tsx parses them).
kind 'answer': a reply row that ended its turn (stop_reason end_turn), the same text as 'reply'.
A subagent's rows follow the main ones with a fifth element, its agent id; its opening prompt reads as its
description (.meta.json).
kind 'compact': the /compact boundary marker, text = its trigger ('manual' | 'auto'); the post-compact summary
user row (isCompactSummary) is skipped.
iso: the record's transcript timestamp ('' when absent).
kind 'tokens': after a turn, the tokens its API calls used, text = 'INPUT CACHE_READ CACHE_WRITE OUTPUT COST' (COST: the
cost-weighted sum in uncached-input tokens); uuid = the turn's prompt, or for a turn no prompt started (a background
agent's hand-back) its answer; iso = ''. A prompt can get two (a later promptless turn with no answer text).
kind 'behavior': after each 'tokens' row, the same turn's COST split by what caused it, text = a JSON object
{label: cost}: 're-read' (cache reads: the whole context read again each call), a tool ('Bash git', 'Read',
'MCP <server>', 'Agent'; the context its result added plus the output that called it), 'input' (your message and
attachments), 'reply' (output with no tool call), 'setup' (the first call's system prompt and tools), 'rebuild'
(a cache write far larger than what was new: 'rebuild (idle)' after a gap past the 5m TTL, 'rebuild (model)' after
a model switch, 'rebuild (compact)' after a /compact or a context cut by half, 'rebuild (config)' after an output
style or model setting change). A result's share is estimated from its size (4 characters
a token, an image 1600); the total is the API's own usage.

  scan.py SESSION_ID [TRANSCRIPT]   # TRANSCRIPT defaults to <config dir>/projects/*/SESSION_ID.jsonl
"""
from __future__ import annotations  # `str | None` on the macOS system python3 (3.9)

import glob
import json
import os
import re
import sys
from datetime import datetime

KEEP = re.compile(r"^\s*(#{1,3}\s|```|~~~)")
# a tool result's size in tokens is estimated from its characters; an image's base64 counts as one image
IMAGE_TOKENS = 1600
B64 = re.compile(r'"data":\s*"[A-Za-z0-9+/=]{200,}"')


def find(session_id: str) -> str | None:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    hits = glob.glob(os.path.join(base, "projects", "*", f"{session_id}.jsonl"))
    return max(hits, key=os.path.getmtime) if hits else None


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


# a prompt's label: its text, or [Image] for a message that is only an image (it has no text to show)
def prompt_of(content) -> str:
    text = text_of(content)
    if not text.strip() and isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "image" for b in content):
        return "[Image]"
    return text


# each token's price relative to an uncached input token: Anthropic's ratios, the same for every model
READ, WRITE_5M, WRITE_1H, OUT = 0.1, 1.25, 2, 5


# the turn's usage, one per API call: a call's content blocks are separate records sharing message.id, the last
# record holding its final usage
def tokens(owner: str | None, usage: dict):
    if owner and usage:
        total, cost = [0, 0, 0, 0], 0.0
        for u in usage.values():
            fresh, read, write, out = (u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
            hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
            total = [a + b for a, b in zip(total, (fresh, read, write, out))]
            cost += fresh + READ * read + WRITE_1H * hour + WRITE_5M * (write - hour) + OUT * out
        yield [owner, "tokens", " ".join(map(str, [*total, round(cost)])), ""]


# owner: the row a turn's usage counts toward, its prompt or, for a turn that starts after the prompt's turn answered
# (no prompt row), that turn's answer (None until it arrives; with none, the prompt)
def rows(path: str, side: bool = False):
    prompt = owner = None
    usage, done = {}, False
    # the breakdown's state: calls (message id -> what came in before it, the tools it called, its usage), what came in
    # since the last call, tool id -> label, and across turns the last call's time, model and output
    calls, inbox, names, last = {}, [], {}, {"ts": None, "model": None, "out": 0, "compact": False, "config": False, "ctx": 0}

    def flush(who):
        yield from tokens(who, usage)
        yield from behavior(who, calls, last)

    for row in turns(path, side):
        kind = row[1]
        if kind == "usage":
            if done:
                yield from flush(owner)
                owner, usage, done, calls = None, {}, False, {}
            usage[row[2]] = row[3]
            if row[2] not in calls:
                calls[row[2]] = {"in": inbox, "tools": [], "usage": None, "config": last["config"]}
                inbox, last["config"] = [], False
            calls[row[2]]["usage"] = row[3]
            continue
        if kind == "tooluse":
            names[row[3][0]] = row[3][1]
            if row[2] in calls:
                calls[row[2]]["tools"].append(row[3][1])
            continue
        if kind == "result":
            inbox.append((names.get(row[2], "input") if row[2] else "input", row[3]))
            continue
        if kind == "prompt":
            yield from flush(owner or prompt)
            prompt = owner = row[0]
            usage, done, calls = {}, False, {}
            inbox.append(("input", size(row[2])))
        elif kind == "answer":
            owner, done = owner or row[0], True
        elif kind == "compact":
            last["compact"] = True
        elif kind == "config":
            last["config"] = True
            continue
        yield row
    yield from flush(owner or prompt)


# attachments that mean the system prompt changed (output style, model setting): the cache is written again after them
CONFIG_ATTACHMENTS = {"output_style", "model"}


# a tool call -> its breakdown label: Bash by its command's first word, an MCP tool by its server
def label(name: str, args) -> str:
    if name.startswith("mcp__"):
        server = name.split("__")[1] if name.count("__") >= 1 else name
        return "MCP " + re.sub(r"^claude_ai_", "", server)
    if name == "Bash":
        word = command_head(str((args or {}).get("command") or ""))
        return f"Bash {word}" if word else "Bash"
    return name


# a segment that only sets up the shell (cd, export, a bare assignment) names nothing; a prefix runs the next word
SETUP = {"cd", "pushd", "popd", "export", "set", "unset", "source", ".", "local", "true", ":", "shopt", "trap", "[", "[[", "test"}
PREFIX = {"sudo", "time", "env", "nohup", "exec", "command", "builtin", "do", "then", "else", "elif", "!"}
# a loop or condition's header names nothing (for f in …; while read …): the body after do/then does
KEYWORD = {"for", "while", "until", "if", "case", "select", "done", "fi", "esac", "}"}


# split a shell command at ; && || | & and newlines outside quotes, $( ) and backticks
def segments(cmd: str) -> list:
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
def word_end(text: str) -> int:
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
def command_head(cmd: str) -> str:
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


# a tool result's (or prompt's, attachment's) size in tokens, estimated
def size(content) -> int:
    if isinstance(content, str):
        images = len(B64.findall(content))
        return max(1, len(B64.sub("", content)) // 4 + images * IMAGE_TOKENS)
    if isinstance(content, list):
        total = 0
        for b in content:
            if isinstance(b, dict) and b.get("type") == "image":
                total += IMAGE_TOKENS
            elif isinstance(b, dict) and b.get("type") == "text":
                total += len(b.get("text") or "") // 4
            elif b is not None:
                total += size(json.dumps(b, ensure_ascii=False))
        return max(1, total)
    return 1


def seconds(iso: str):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


# a turn's cost split by cause, each call on its own: its cache reads are the context read again; what it wrote to the
# cache (and its uncached input) is what came in since the last call, shared by size, the excess over that a rebuild;
# its output goes to the tools it called, or to the reply
def behavior(owner: str | None, calls: dict, last: dict):
    if not owner or not calls:
        return
    spent: dict[str, float] = {}

    def add(key, cost):
        if cost > 0:
            spent[key] = spent.get(key, 0) + cost

    for call in calls.values():
        u = call["usage"] or {}
        fresh, read, write, out = (u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
        hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
        add("re-read", READ * read)
        new = fresh + write
        unit = (fresh + WRITE_1H * hour + WRITE_5M * (write - hour)) / new if new else 0
        came = sum(n for _, n in call["in"]) + last["out"]
        ts, model = seconds(u.get("_ts") or ""), u.get("_model")
        ctx = fresh + read + write
        # the whole previous context read back from the cache: nothing was rebuilt, what is new only came in bigger than
        # estimated (images, PDFs, large results): it all goes to what came in
        hit = last["ctx"] and read >= last["ctx"] * 0.9
        extra = new - (came + 2000) if new > came * 1.5 + 5000 and not hit else 0
        if extra > 0:
            if last["ts"] is None:
                why = "setup"
            # a compact that left no boundary row (auto-compact, /clear-like resets) shows as a context cut by half
            elif last["compact"] or (last["ctx"] and ctx < last["ctx"] / 2):
                why = "rebuild (compact)"
            elif model and last["model"] and model != last["model"]:
                why = "rebuild (model)"
            elif ts and last["ts"] and ts - last["ts"] > 300:
                why = "rebuild (idle)"
            elif call.get("config"):
                why = "rebuild (config)"
            else:
                why = "rebuild"
            add(why, extra * unit)
        rest = (new - max(extra, 0)) * unit
        if came > 0:
            add("reply", rest * last["out"] / came)
            for key, n in call["in"]:
                add(key, rest * n / came)
        else:
            add("input", rest)
        tools = call["tools"]
        for key in tools or ["reply"]:
            add(key, OUT * out / max(1, len(tools)))
        last.update(ts=ts or last["ts"], model=model or last["model"], out=out, compact=False, ctx=ctx)
    yield [owner, "behavior", json.dumps({k: round(v) for k, v in sorted(spent.items(), key=lambda kv: -kv[1]) if round(v) > 0}, ensure_ascii=False), ""]


# the uuids on the conversation's live branch: from the file's last row back along parentUuid (logicalParentUuid across a
# /compact boundary). A /rewind appends nothing; the next row's parent points back at the rewind point, so the rows it left
# behind stay in the file off this branch. None = no row carries parentUuid (nothing to follow, keep every row).
# shortcut: until the first row after a /rewind is written, the last row is still the rewound branch's; the live pane
# prunes on its own (register.tsx, checkRewind)
def branch(links: dict) -> set | None:
    if not links:
        return None
    on, uuid = set(), next(reversed(links))
    while uuid and uuid not in on:
        on.add(uuid)
        uuid = links.get(uuid)
    return on


def turns(path: str, side: bool):
    links = {}
    found = list(records(path, side, links))
    on = branch(links)
    return (row for row in found if on is None or row[0] in on)


# every row turns() yields, in file order, filling links (uuid -> parent) from the main rows as it goes
# perf: the branch needs the tool result lines' links, so those are parsed too (+0.5 s on a 130 MB transcript, 0.8 s before)
def records(path: str, side: bool, links: dict):
    scheduled = False
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            # cheap prefilter: most lines are tool calls/results and progress records; a subagent's file is all sidechain
            if '"isSidechain":true' in line and not side:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if "parentUuid" in r and r.get("uuid") and not r.get("isSidechain"):
                links[r["uuid"]] = r["parentUuid"] or r.get("logicalParentUuid")
            if '"tool_result"' in line:
                # its size, for the turn's cost breakdown: a result row per tool_result block (the line holds the
                # result twice, in message.content and toolUseResult, so count only the message's blocks)
                if r.get("type") == "user" and r.get("uuid") and (side or not r.get("isSidechain")):
                    for b in ((r.get("message") or {}).get("content") or []):
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            yield [r["uuid"], "result", b.get("tool_use_id") or "", size(b.get("content"))]
                continue
            kind, uuid = r.get("type"), r.get("uuid")
            # local patch: a scheduled task's turn (its prompt is a meta row) vs one the person started
            if kind == "user" and not r.get("isSidechain"):
                if r.get("turnOrigin") == "scheduled" or r.get("scheduledTaskId"):
                    scheduled = True
                elif not r.get("isMeta") and (r.get("origin") or {}).get("kind") in (None, "human", "composer"):
                    scheduled = False
            if not uuid or (r.get("isSidechain") and not side) or r.get("isMeta") or r.get("isCompactSummary"):
                continue
            ts = r.get("timestamp") or ""
            if kind == "user":
                origin = (r.get("origin") or {}).get("kind")
                text = prompt_of((r.get("message") or {}).get("content"))
                # only the person's own input; task notifications, peers and plugins carry another origin
                if origin in (None, "human", "composer") and text.strip() and not text.startswith("[Request interrupted"):
                    yield [uuid, "prompt", text, ts]
            elif kind == "attachment":
                att = r.get("attachment") or {}
                yield [uuid, "result", "", size(json.dumps(att, ensure_ascii=False))]
                # an output style or model setting changed: the system prompt with it, so the next call rewrites the cache
                if att.get("type") in CONFIG_ATTACHMENTS:
                    yield [uuid, "config", att.get("type"), ts]
                # a mid-turn message with an image carries a content-block list; register.tsx .trim()s it
                text = prompt_of(att.get("prompt"))
                if att.get("type") == "queued_command" and att.get("humanTurn") and text.strip():
                    yield [uuid, "prompt", text, ts]
            elif kind == "system":
                content = r.get("content") or ""
                if r.get("subtype") == "local_command" and "<command-name>" in content:
                    yield [uuid, "prompt", content, ts]
                elif r.get("subtype") == "compact_boundary":
                    yield [uuid, "compact", (r.get("compactMetadata") or {}).get("trigger") or "", ts]
            elif kind == "assistant":
                msg = r.get("message") or {}
                if msg.get("id") and isinstance(msg.get("usage"), dict):
                    yield [uuid, "usage", msg["id"], {**msg["usage"], "_ts": ts, "_model": msg.get("model")}]
                for b in msg.get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and msg.get("id"):
                        yield [uuid, "tooluse", msg["id"], [b.get("id") or "", label(b.get("name") or "?", b.get("input"))]]
                text = text_of(msg.get("content"))
                lines = [ln for ln in text.split("\n") if KEEP.match(ln)]
                reply = "answer" if msg.get("stop_reason") == "end_turn" else "reply"
                if any(ln.lstrip().startswith("#") for ln in lines):
                    yield [uuid, reply, "\n".join(lines), ts]
                elif scheduled and len(text.strip()) <= 12:
                    # local patch: a scheduled turn's "nothing new" one-liner is noise, not an answer worth a row
                    pass
                elif text.strip():
                    # no headings: its start is enough for the one-line preview register.tsx draws
                    yield [uuid, reply, text[:2000], ts]


# the transcript's subagents' rows, each led by its task: <session>/subagents/agent-<id>.jsonl (+ .meta.json)
# shortcut: reads every subagent file on each scan; a session with hundreds of agents wants a per-agent request
def all_rows(path: str):
    yield from rows(path)
    folder = os.path.join(path[: -len(".jsonl")], "subagents")
    for sub in sorted(glob.glob(os.path.join(folder, "agent-*.jsonl"))):
        agent = os.path.basename(sub)[len("agent-") : -len(".jsonl")]
        try:
            with open(sub[: -len(".jsonl")] + ".meta.json", encoding="utf-8") as f:
                task = (json.load(f).get("description") or "").strip()
        except (OSError, ValueError):
            task = ""
        first = True
        for row in rows(sub, side=True):
            # its opening row is the whole task brief: the short description labels it better
            if first and row[1] == "prompt" and task:
                row[2] = task
            first = False
            yield [*row, agent]


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: scan.py SESSION_ID [TRANSCRIPT]", file=sys.stderr)
        return 2
    path = sys.argv[2] if len(sys.argv) > 2 else find(sys.argv[1])
    if not path or not os.path.isfile(path):
        print("[]")
        return 0
    json.dump(list(all_rows(path)), sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
