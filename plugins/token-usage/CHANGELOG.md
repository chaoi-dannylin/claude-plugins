# Changelog

## 0.2.1 — 2026-12-05

### Fixed

- 快取失效重建的判斷與 prompt-toc 0.10.2 一致：上一次的上下文有整段從快取讀回來就不算重建（多出來的寫入是新內容比估算大，照比例分給新內容）；原因細分為 開場／compact（含上下文砍半）／切模型／閒置超過 TTL／改設定（output style、模型設定），原本的「compact/設定變更」拆開。
- Bash 細項取真正執行的程式：`B=$(cat x); curl …` 是 curl，`for …; do wc …; done` 是 wc（與 prompt-toc 共用同一份解析邏輯）。

## 0.2.0 — 2026-12-05

### Added

- `--list [N] [關鍵字]`：列出最近 N 個 session（預設 15）：編號、ID、最後活動、輪數、加權花費、標題（/rename 的名稱，沒有就用 Claude 自動產的標題）、第一句、目錄，＊標目前這個 session。關鍵字比對標題與第一句，先只讀標題，符合的才計算花費。
- 用編號挑：`token_usage.py 3` 或 `#3` 是清單的第 3 個，不用記 session ID。
- 單一 session 報告的開頭多了標題、期間（本機時間）、輪數，以及各模型的花費占比（主對話中途切過模型會註明）。
- `--days` 報告多一張「最貴的 session」排名。
- 單元測試 `scripts/test_token_usage.py`（12 個，相容 Python 3.9）。

## 0.1.1 — 2026-12-05

### Fixed

- 不帶參數時依 `CLAUDE_CODE_SESSION_ID` 取執行它的 session，同時開多個 session 不會抓錯；補 `--help`。

## 0.1.0 — 2026-12-04

- 第一版：依行為統計 token（讀檔、Bash 細到指令、瀏覽器、MCP、子 agent、上下文重讀、快取失效重建），最貴的單次工具結果與 prompt，近 N 天彙總。
