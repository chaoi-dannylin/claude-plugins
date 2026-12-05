# prompt-toc

> Fork of [weskao/weskao-agent-plugins](https://github.com/weskao/weskao-agent-plugins) prompt-toc 0.9.3 (MIT, © Wes Kao), adding **Show cost breakdown** (what a costly prompt's cost went to). Images below are from the original repo.

A Markdown-style table of contents of your session in a side pane: every prompt you typed, and the `#`–`###` headings of each reply under it. Press a row to scroll the transcript there.

## Install

```bash
claude plugin marketplace add chaoi-dannylin/claude-plugins
claude plugin install prompt-toc@chaoi-claude-plugins
```

Needs Claude Code 2.1.287 or later (mods load by default) and `python3` (3.9 or later, the macOS system one is fine) on `PATH`.

## Use

| Command | Does |
| --- | --- |
| `/prompt-toc` | Toggle the pane: close it when shown, otherwise open it (a pane behind another tab comes to the front) |
| `/prompt-toc <keyword>` | Open the pane filtered to rows containing the keyword |
| `/prompt-toc-open`, `/prompt-toc-close` | Turn the mod on or off |
| `/prompt-toc-export [path]` | Write the index as a Markdown file |
| `/prompt-toc-update` | Update to the latest version (then restart Claude Code) |

At each session start a toast says when a newer version is published (the version list is fetched at most every 10 minutes; this private fork reads it through git in the marketplace clone, so it needs the same GitHub access the install did).

![The update toast: prompt-toc 0.8.1 is available: run /prompt-toc-update](https://raw.githubusercontent.com/weskao/weskao-agent-plugins/main/assets/prompt-toc/update-toast-prompt-toc.jpeg?v=2)

![prompt-toc demo: click a prompt in the side pane and the transcript scrolls to it](https://raw.githubusercontent.com/weskao/weskao-agent-plugins/main/assets/prompt-toc/demo.gif?v=5)

### All and Prompts

The chips at the top of the pane switch between two views of the same session.

**All** puts what came back under each prompt: the `#`–`###` headings of the reply, or, when the reply has none, a `↳` line with the start of the final answer. Each turn gets its own line, including turns started by a background agent reporting back, so a long `/orch` run lists every update and not only the last one. Use it to find the turn where something was said or decided, not only the question that led to it.

![The All view: each prompt with a ↳ preview of its reply](https://raw.githubusercontent.com/weskao/weskao-agent-plugins/main/assets/prompt-toc/pane-all.jpeg?v=4)

**Prompts** keeps only the lines you typed, one per prompt, numbered and timed. More of the session fits on screen, so it is the quick way to jump back to an earlier request.

![The Prompts view: one numbered, timed row per prompt](https://raw.githubusercontent.com/weskao/weskao-agent-plugins/main/assets/prompt-toc/pane-prompts.jpeg?v=4)

In both views, rows above a `/compact` are dimmed under a `── compacted ──` divider; press *▴ hide earlier* to fold them away. The `▲ top · ▼ end` buttons jump to either end of the list (they work for touch terminals that tap but send no wheel, such as an iPhone SSH app). They show in the docked and the inline pane alike.

Open a subagent's transcript (from the tasks list) and the pane lists that agent instead: its task (the Agent call's description) as the prompt, then the final reply of each of its turns. Switch back and the main conversation returns. `/prompt-toc-export` writes the main conversation only.

Also in the pane:

- **Cost share**: each prompt row ends with its share of the list's token cost, e.g. `41.37%` (up to two decimals, and the rows add up to exactly 100%): 50% or more is bold red, 25% or more bold yellow, under that the theme's subtle gray, distinct from the time's dim (the statusline's tiers). Tokens are weighted by price relative to uncached input (cache read 0.1, cache write 1.25 or 2 for a 1h cache, output 5), so a long turn that mostly re-reads the cache does not outrank a short one with big output; the footer adds the total, `≈ 1.3M tokens (cost-weighted)`. A turn a background agent's hand-back starts shows its share on its own answer, and a subagent's run counts toward the prompt that started it. A subagent's view shares out that agent's own total. `/prompt-toc-export` adds each prompt's in / cache read / cache write / out. Counted live as the turn runs; turn it off with *Show cost share* in ⚙ settings.
- **Cost breakdown**: under each prompt that took 10% or more of the cost, a dim line says what that cost went to, top three first, e.g. `re-read 52% · Bash git 18% · rebuild (idle) 14%`. `re-read` is the context read again on every call (a long session pays it each turn: time for `/compact` or a new session); `rebuild (idle / model / compact / config)` is the whole cache written again after a gap past its TTL, a model switch, a `/compact` (or a context cut by half) or an output style / model setting change; a big write after the whole previous context was read back from the cache is no rebuild, only new content bigger than estimated (an image, a PDF), and goes to what came in; a Bash tool is named by the program it runs, past `cd`, `export`, assignments, `[ ]` tests, loop keywords and `sudo` / `env` prefixes; a tool's share is the context its results added plus the output that called it; `agents` is the prompt's subagents. Shares of a result are estimated from its size; the total is the API's own usage. Turn it off with *Show cost breakdown* in ⚙ settings.
- **🔍 search** (labelled `Search` on Windows and Linux, where the emoji may not render): unfolds a search field under the toolbar that filters the rows as you type, the same filter as `/prompt-toc <keyword>`. Enter (or 🔍 again) folds the field away and keeps the filter as a `filter: … ✕` chip; ✕ clears it. Not shown on mobile, which has no text field.
- **⚙ settings**: *Open pane on start* (wide terminals only), *Show time* (the time of each prompt), *Show cost share* (each prompt's share of the token cost) and *Show cost breakdown* (what a costly prompt's cost went to), all on by default. All are also `/config` rows, synced both ways.
- The row in view is underlined as you scroll (the topmost one; at the very end of the transcript, the last one), and a `/compact` divider can hide or show the rows above it.

## Privacy

The pane is built from the session transcript already on your disk (`scripts/scan.py` reads it). Nothing is sent anywhere. The only network request is the version check (at most every 10 minutes), a plain GET of the public `marketplace.json` on raw.githubusercontent.com.

## License

MIT
