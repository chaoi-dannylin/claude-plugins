---
name: token-usage
description: 統計 Claude Code session 的 token 花在哪些「行為」上——讀檔、Bash（細到指令）、瀏覽器、各 MCP 工具、子 agent、上下文重讀、快取失效重建（閒置／切模型／compact／改設定），並列出最貴的單次工具結果與最貴的 prompt。可看目前 session、指定 session，或近 N 天跨 session 彙總（含最貴的 session 排名）；也能列出最近的 session 讓使用者挑。觸發：「token 花在哪」「這個 session 為什麼這麼貴」「統計 token 用量」「哪個工具最吃 token」「最近一週 token 都花去哪」「列出最近的 session」「看第 3 個 session」「找有 XX 的 session」「/token-usage」。
---

# token-usage

讀本機 transcript（`~/.claude/projects/*/<session>.jsonl`）算出每次 API 呼叫的花費，再歸到造成它的行為。
不外送任何資料。腳本相容 Python 3.9（macOS 內建 `python3` 可直接跑）。

## 執行

腳本在本 skill 目錄的 `scripts/token_usage.py`（用 skill 載入時顯示的 Base directory 組絕對路徑）：

| 要看 | 指令 |
|---|---|
| 目前這個 session | `python3 <skill 目錄>/scripts/token_usage.py` |
| 列出最近的 session | `python3 <skill 目錄>/scripts/token_usage.py --list`（預設 15 個，`--list 30` 改數量） |
| 用關鍵字找 session | `python3 <skill 目錄>/scripts/token_usage.py --list 看板`（比對標題與第一句） |
| 清單裡的第 N 個 | `python3 <skill 目錄>/scripts/token_usage.py 3`（重新取最近清單的第 3 個） |
| 指定 session（ID 前綴即可） | `python3 <skill 目錄>/scripts/token_usage.py b1c8ac2e` |
| 近 N 天跨 session 彙總 | `python3 <skill 目錄>/scripts/token_usage.py --days 7`（含最貴的 session 排名） |
| 明細列數 | 加 `--top 20`（預設 10） |

不帶參數時取執行它的那個 session（環境變數 `CLAUDE_CODE_SESSION_ID`），同時開好幾個 session 也不會抓錯；不在 Claude Code 裡跑才退回「目前目錄對應專案」最近異動的 transcript。
使用者說「這個 session」直接不帶參數。說「上一個」「昨天那個」「某某那個」或不確定是哪個時，先跑 `--list`（有關鍵字就帶上），
把清單表格原樣給使用者（表格短，# 編號、標題、第一句、花費就是讓人挑的），使用者說「第 3 個」再跑 `token_usage.py <那一列的 ID>`。
用 ID 而不是編號重跑：清單排序依最後修改時間，中間有 session 在動的話編號會位移。清單裡的 ＊ 是目前這個 session。

## 回報方式

腳本輸出是 Markdown。不要整份貼回，挑重點回答使用者的問題：

1. 第一句給結論：錢主要花在哪一兩類（含占比）
2. 若「快取失效重建」或「上下文重讀」排前面，說明原因與可行動的建議（見下表）
3. 點名最貴的 1～3 個具體動作（「最貴的單次工具結果」或「依 prompt」表）

| 排前面的是 | 代表 | 建議 |
|---|---|---|
| 上下文重讀 | 對話太長，每輪都重讀整段 | `/compact`，或換題目時開新 session |
| 快取失效重建・閒置超過 TTL | 離開太久回來，整段重寫快取 | 長時間離開前先收尾，回來若換題直接開新 session |
| 快取失效重建・切模型 | 中途 `/model` 換模型 | 在新 session 開頭就選好模型 |
| 快取失效重建・compact | compact 或上下文被砍半 | 正常現象；太頻繁代表對話太長 |
| 快取失效重建・改設定 | 中途改 output style／模型設定，系統提示跟著變 | 在 session 開頭就設定好 |
| 快取失效重建・開場 | 第一次呼叫寫入系統提示與工具 | 每個 session 都有，不用處理 |
| 某工具（Read、Bash cat、瀏覽器截圖…） | 該類輸出太大 | 用範圍讀取、grep 過濾、交給子 agent 摘要 |
| 使用者訊息/附件 | 貼大段文字、圖片、skill 內容、hook 注入 | 檢查是否有每輪注入的大段提醒 |

## 歸因方式（被問到數字怎麼算時說明）

- 權重與 prompt-toc 相同：相對未快取輸入，cache 讀 0.1、cache 寫 1.25（1 小時 TTL 為 2）、輸出 5
- 新寫入快取的部分按大小分給上一次呼叫後新進上下文的內容（工具結果歸該工具）；寫入量遠大於新內容、且上一次的上下文沒有從快取讀回來時，超出部分歸「快取失效重建」，依上下文縮水（compact）、模型、時間間隔、設定變更判斷原因；快取有整段讀回來時，多出來的寫入只是新內容比估算大（圖片、PDF），照比例分給新內容
- Bash 細項取「真正執行的程式」：略過 cd、export、變數賦值、`[ ]` 判斷、for/if 等關鍵字與 sudo/env/time 前綴
- 輸出歸給該次呼叫下的工具，沒下工具則歸「回覆文字/思考」
- 子 agent 單獨計算並列在「依行為」，不分攤到 prompt
- 工具結果大小用字元數估算（只用於比例），所以細項是近似值；總量來自 API 回傳的實際用量
- 跨模型合計只看相對大小（各模型單價不同）
