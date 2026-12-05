# claude-plugins

Claude Code 插件市集（私有，市集名 `chaoi-claude-plugins`）。

| 插件 | 版本 | 內容 |
|---|---|---|
| `prompt-toc` | 0.10.2 | [weskao/weskao-agent-plugins](https://github.com/weskao/weskao-agent-plugins) 的 prompt-toc 0.9.3 升級版（MIT，© Wes Kao）。多了 **Show cost breakdown**：花費占 10% 以上的 prompt 底下，列出這一輪錢花去哪。詳見 `plugins/prompt-toc/CHANGELOG.md` |
| `token-usage` | 0.2.1 | skill：統計 token 花在哪些行為上；單一 session、近 N 天彙總、列出最近的 session 挑著看。詳見 `plugins/token-usage/CHANGELOG.md` |

## 怎麼用

### prompt-toc：側邊面板（日常看這個就夠）

`/prompt-toc` 開關面板。每列尾巴是那一輪占整場花費的比例；占 10% 以上的，底下多一行灰字寫錢花在哪：

```
3  升級過的 prompts 顯示 是異動了什麼          61.95%
   re-read 62% · reply 10% · Bash cat 9%
```

| 標籤 | 意思 | 偏高時 |
|---|---|---|
| `re-read` | 每次呼叫都重讀整段上下文 | `/compact` 或換題時開新 session |
| `rebuild (idle)` | 閒置超過快取 TTL，整包重寫 | 長時間離開前先收尾 |
| `rebuild (model)` / `rebuild (compact)` / `rebuild (config)` | 切模型、compact（或上下文被砍半）、改 output style／模型設定造成重建 | 開頭就選好模型與設定 |
| `Read`、`Bash git`、`MCP …`、`Agent` | 該工具的結果（加上叫它的輸出） | 範圍讀取、grep 過濾、交給子 agent 摘要 |
| `input` / `reply` / `setup` | 你的訊息與附件／回覆／第一輪的系統提示 | |

⚙ Settings 的 *Show cost breakdown* 可關。

### token-usage：要深入查或看加總時

直接跟 Claude 說，不用記指令：

| 想知道 | 這樣說 |
|---|---|
| 這個 session 花在哪 | 「這個 session token 花在哪」 |
| 最近幾天總共花在哪、哪個 session 最貴 | 「最近一週 token 都花去哪」 |
| 挑一個以前的 session | 「列出最近的 session」→「看第 3 個」 |
| 找特定 session | 「找有 看板 的 session」 |

和面板的差別：面板只看眼前這個 session、每輪前 3 大來源；token-usage 能看任何 session、跨天加總、最貴的單次工具結果（哪個檔、哪個指令）。

## 安裝

### 有 repo 權限（自己的 Mac）

需要能存取此私有 repo 的 git 憑證（`gh auth login` 即可）。自己的機器用 `claude-env` 的 bootstrap 會自動裝；手動的話：

```bash
claude plugin marketplace add chaoi-dannylin/claude-plugins
claude plugin uninstall prompt-toc@weskao-agent-plugins   # 裝過 Wes 原版才需要：同名不能同時啟用
claude plugin install prompt-toc@chaoi-claude-plugins
claude plugin install token-usage@chaoi-claude-plugins
```

### 沒有 repo 權限（分享給同事）

這邊 `make zip` 產生 `dist/claude-plugins-toc<版本>-usage<版本>.zip` 傳給對方，對方解壓到 `~/claude-plugins` 後：

```bash
claude plugin uninstall prompt-toc@weskao-agent-plugins   # 裝過 Wes 原版才需要
claude plugin marketplace add ~/claude-plugins
claude plugin install prompt-toc@chaoi-claude-plugins
claude plugin install token-usage@chaoi-claude-plugins
```

更新時傳新的 zip，對方解壓覆蓋同一個資料夾後跑 `claude plugin marketplace update chaoi-claude-plugins` 和兩個 `claude plugin update`。

兩種裝法裝完都要重開 Claude Code 或 `/reload-plugins`。需要 Claude Code 2.1.287 以上、`python3` 3.9 以上（macOS 內建即可）。

## 開發

```bash
make help     # 列出指令
make test     # 全部測試：prompt-toc mod、scan.py、token-usage（用 /usr/bin/python3，確保 3.9 相容）
make check    # 測試＋市集驗證＋plugin.json 與 marketplace.json 版本一致檢查，push 前跑
make zip      # 打包 HEAD 給沒有權限的人
make update   # push 後更新本機已裝的插件，再 /reload-plugins
```

改版流程：改程式 → `make check` → 升 `plugins/<name>/.claude-plugin/plugin.json` 與 `.claude-plugin/marketplace.json` 的 version、寫 CHANGELOG → commit、push → `make update`。

- Python 腳本要維持 3.9 相容：插件執行時用的是 `PATH` 上的 `python3`，Mac 上常是 `/usr/bin/python3`（3.9），3.10 語法會讓功能整個失效。
- prompt-toc 的更新提示：私有 repo 抓不到公開網址，會改用 git 從 `~/.claude/plugins/marketplaces/chaoi-claude-plugins` 讀遠端版本，所以 push 新版後各台會跳提示。
