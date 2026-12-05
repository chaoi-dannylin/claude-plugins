#!/usr/bin/env python3
"""每個插件的 plugin.json 版本要跟 marketplace.json 一致，否則 `claude plugin update` 不會更新。"""
import json
import sys

market = json.load(open(".claude-plugin/marketplace.json", encoding="utf-8"))
bad = 0
for p in market["plugins"]:
    own = json.load(open(f"{p['source']}/.claude-plugin/plugin.json", encoding="utf-8"))["version"]
    ok = own == p.get("version")
    bad += not ok
    print(f"{'ok ' if ok else 'BAD'} {p['name']}: plugin.json {own} · marketplace.json {p.get('version')}")
sys.exit(1 if bad else 0)
