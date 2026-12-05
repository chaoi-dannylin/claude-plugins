# Changelog

All notable changes to prompt-toc. Versions follow [Semantic Versioning](https://semver.org/).

## 0.11.0

- 新設定 **Beside only**（⚙ Settings 與 `/config`，預設開）：面板只放在對話右側。Claude Code 只在 fullscreen 且終端 ≥ 110 欄時才把面板放右側，其他情況會放到提示列上方；開著這個設定時，那種情況只顯示一行提示（拉寬終端，或開 fullscreen `CLAUDE_CODE_NO_FLICKER=1`），拉寬後自動回到右側並顯示完整列表。關掉就恢復原本行為。

## 0.10.3

- `/prompt-toc-export` 的回覆不再自帶 `prompt-toc:` 前綴：Claude Code 本身會在指令回覆前加插件名，原本顯示成 `prompt-toc: prompt-toc: exported …`。

## 0.10.2 — 2026-12-05

### Fixed

- **No more unexplained `rebuild`.** A big cache write after a call that read the whole previous context back from
  the cache is no rebuild: the cache held, the new content only came in bigger than its estimate (an image, a PDF, a
  large result), so it now goes to what came in. Most `rebuild` without a cause were this. The real rebuilds get a
  cause: `rebuild (config)` after an output style or model setting change (its attachment marks the call after it),
  and `rebuild (compact)` also for a context cut by half that left no boundary row. Checked on the 12 largest local
  sessions (2,434 turns): the breakdown still adds up to each turn's cost, and no `rebuild` is left without a cause.
- **Bash labels name the program that runs.** `B=$(cat …/nginx_basic_auth); curl …` read as `Bash nginx_basic_auth);`;
  the command is now split at `;` `&&` `||` `|` outside quotes and `$( )`, and the label skips `cd`, `export`,
  assignment-only segments, `[ ]` tests, `for` / `if` / `while` headers and `sudo` / `env` / `time` prefixes:
  `Bash curl`, and `for f in …; do wc -l $f; done` reads as `Bash wc`.

## 0.10.1 — 2026-12-05

### Fixed

- **The rescan runs on the macOS system `python3` (3.9).** scan.py's `str | None` annotations raised a TypeError at
  import there, so on a Mac whose `PATH` finds `/usr/bin/python3` first every rescan failed: no token counts after a
  resume or /compact, and no cost breakdown at all. `from __future__ import annotations` keeps them unevaluated.
- **The update toast works with this private repo.** When the public GET of the catalog fails, the check fetches
  the marketplace's own clone (`~/.claude/plugins/marketplaces/chaoi-claude-plugins`) with git, using the
  credentials the marketplace was added with, and reads `origin/HEAD`'s catalog. Still at most once per 10 minutes.

## 0.10.0 — 2026-12-04

Fork of weskao-agent-plugins prompt-toc 0.9.3, published from chaoi-dannylin/claude-plugins.

### Added

- **Show cost breakdown: a costly prompt says what its cost went to.** Under each prompt row that took 10% or more
  of the list's cost, one dim line names its top three causes as shares of that prompt: `re-read` (the whole
  context read again on every call), a tool (`Bash git`, `Read`, `MCP claude-in-chrome`, `Agent`: the context its
  result added plus the output that called it), `input` (your message and attachments), `reply`, `setup` (the first
  call's system prompt and tools), `agents` (its subagents' runs) and the cache rebuilds, named by cause:
  `rebuild (idle)` after a gap past the 5m TTL, `rebuild (model)` after a model switch, `rebuild (compact)` after a
  /compact. A new ⚙ setting and /config row, on by default. The breakdown comes from the transcript (scan.py's new
  `behavior` rows, which add up to each turn's `tokens` cost), so the pane rescans once at the end of each turn while
  it is shown. `/prompt-toc-export` adds every prompt's breakdown after its token counts.

### Changed

- The `▴ hide earlier` / `▾ show N earlier` button by a /compact divider is a solid accent pill, so it reads as a control.
- A scheduled task's turn (a /loop or cron wake-up) no longer lists its short "nothing new" one-liner as an answer.
- `/prompt-toc-update` and the update check follow this fork's marketplace (`chaoi-claude-plugins`); the repo is private, so the check stays silent and only `/prompt-toc-update` updates (fixed in 0.10.1).

## 0.9.3 — 2026-11-03

### Fixed

- **Pressing a reply heading scrolls the transcript again: it lands on its reply's top, with no error toast.**
  A heading press used to move nothing and only toast. Claude Code (checked on 2.1.317) looks up a
  scroll `{ key }` only in a mod's own pane and band, and moves the transcript by whole rows only (`{ requestId }`,
  no offset), so no mod can land on a heading inside a reply: the section's scroll was always refused (`no element
  of its own is drawn under that key`). A heading press now sends the reply's scroll alone.

### Removed

- **Replies are no longer cut into keyed heading sections.** The cut drew every reply with headings once per
  heading for a jump the engine never allowed; a reply is now drawn whole, as the engine draws it.

## 0.9.2 — 2026-11-01

### Fixed

- `/prompt-toc-update` in a copy added from the Claude directory now says the directory keeps it up to date, instead of suggesting a marketplace install that would load a second copy.

## 0.9.1 — 2026-10-29

### Fixed

- **`/rewind` (and Esc Esc) now removes the rewound prompts and headings from the pane.** A rewind raises
  no event and writes nothing to the transcript until the next row, so the pane kept every entry. It now
  notices the conversation's user-turn count falling, on the next row drawn or the next prompt, and drops
  the main conversation's entries after the last prompt still in memory (a mid-turn prompt and a slash
  command between kept prompts stay). The turn after a rewind rescans the transcript, keeping that turn's
  rows the file does not hold yet, and the scanner now follows only the live branch (`parentUuid` back from
  the last row, across `/compact` boundaries), so a `/resume` or reload no longer brings rewound rows back.
  A subagent's list from a rewound turn stays.

## 0.9.0 — 2026-10-28

### Changed

- **A bare `/prompt-toc` now toggles the pane.** It closes the pane when the pane is the one shown, and opens it otherwise, clearing the filter. A pane sitting behind another tab is brought to the front, not closed. `/prompt-toc <keyword>` still always opens the pane, filtered.

## 0.8.1 — 2026-10-22

### Fixed

- **The `── compacted ──` divider appears after a live `/compact` again.** It waited on the
  `classic.PostCompact` / `classic.SessionStart` hooks, which Claude Code's built-in
  `cc-plugin-sec-default` sends past every user-installed mod, so it only showed after a reload
  or `/prompt-toc`. The pane now rescans when the context fill reported by the session falls by
  more than half, the signature of a finished compaction, and clears the follow memory of the
  rows the compact removed. Those two dead hooks are gone; an in-process `/resume` keeps
  rebuilding the index from the first row of the new session drawn on screen.

## 0.8.0 — 2026-10-21

### Changed

- **Removed the `▲ up` / `down ▼` page chips.** The jump chips now carry their glyphs: `▲ top · ▼ end`.

## 0.7.1 — 2026-10-20

### Changed

- **Update check every 10 minutes instead of once a day.** The marketplace version list is fetched at most every
  10 minutes and the result is reused in between, so every session start toasts while a newer version is pending.

## 0.7.0 — 2026-10-20

### Added

- **Update reminder and `/prompt-toc-update`.** Once a day at most, a toast says when a newer version is
  published to weskao-agent-plugins. `/prompt-toc-update` refreshes the marketplace and updates the mod;
  restart Claude Code to load it.

## 0.6.1 — 2026-10-20

### Changed

- **Low cost shares are subtle gray.** A share under 25% now uses the theme's subtle color in regular
  weight, so it no longer matches the dim time beside it.
- **The whole filter row takes the click.** Pressing anywhere on the open `filter rows` row, out to the
  pane's right edge, focuses the field; the row no longer highlights on hover.

### Fixed

- Pressing one of two same-text headings in a reply no longer highlights both.
- Grouping rows by agent is faster on large sessions (5,000 rows: 6.9 ms to 0.06 ms).

## 0.6.0 — 2026-10-20

### Added

- **Cost share per prompt.** Each prompt row ends with its share of the session's token cost, e.g.
  `41.37%` (up to two decimals, rows add up to exactly 100%; bold red from 50%, bold yellow from 25%, dim under that, as in the statusline), and the footer shows the cost-weighted total.
  Tokens are weighted by price (cache read 0.1, cache write 1.25 or 2, output 5, relative to
  uncached input), so the heaviest row is the one that cost the most, not the one with the most
  tokens. A background agent's hand-back turn shows its own share on its answer, a subagent's run
  counts toward the prompt that started it, and a subagent's view shares out that agent's total.
  The *Show cost share* setting (⚙ and `/config`, on by default) turns it off;
  `/prompt-toc-export` adds each prompt's in / cache read / cache write / out. It counts live as
  the turn runs, and a rescan reads the same from the transcript.

## 0.5.0 — 2026-10-18

### Changed

- The `filter: … ✕` chip's clear button now lights up on hover, and only the ✕ presses; the
  keyword beside it is a plain label.

## 0.4.0 — 2026-10-18

### Added

- **Subagent views.** Open a subagent's transcript from the tasks list and the pane lists that
  agent instead of the main conversation: its task (the Agent call's description) as the prompt,
  then the final reply of each of its turns. Switch back and the main list returns.
  `/prompt-toc-export` still writes the main conversation only.
- **🔍 search field** in the pane toolbar. It filters rows as you type, sharing the keyword with
  `/prompt-toc <keyword>`; Enter folds it into the `filter: … ✕` chip. Labelled `Search` on
  Windows and Linux, and not shown on mobile.

### Fixed

- Each turn keeps its own final-reply line in the All view. Turns started by a background agent
  reporting back used to replace each other under the previous prompt, so a long `/orch` run
  showed only its last update.
- The follow underline now reaches the last entry when the transcript ends on a short exchange.

### Changed

- Install steps point at the renamed marketplace, `weskao-agent-plugins`.

## 0.3.0 — 2026-10-18

### Added

- `▲ up` / `down ▼` page chips beside `↑ top · ↓ end`, for touch terminals that tap but send no
  wheel. Shown in the docked and the inline pane.

## 0.2.3 — 2026-10-17

### Changed

- README demo GIF.

## 0.2.2 — 2026-10-17

### Changed

- README notes that both settings are on by default.

## 0.2.1 — 2026-10-17

### Changed

- README introduces the All and Prompts views.

## 0.2.0 — 2026-10-16

### Changed

- Settings are capitalized (*Open pane on start*, *Show time*) and both on by default.

## 0.1.0 — 2026-10-16

First release: a side pane listing every prompt and the `#`–`###` headings of each reply (or a
`↳` preview of a headingless reply); press a row to scroll there. All / Prompts chips, time per
prompt, follow-viewport underline, `/compact` divider with fold, settings synced with `/config`,
`/prompt-toc <keyword>` filter and `/prompt-toc-export [path]` Markdown export.
