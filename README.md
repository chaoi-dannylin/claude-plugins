# claude-plugins

Claude Code 插件市集（私有）。

| 插件 | 內容 |
|---|---|
| `prompt-toc` | [weskao/weskao-agent-plugins](https://github.com/weskao/weskao-agent-plugins) 的 prompt-toc 0.9.3 升級版（MIT，© Wes Kao）。多了 **Show cost breakdown**：花費占 10% 以上的 prompt 底下，列出這一輪錢花去哪（上下文重讀、快取重建原因、各工具、子 agent）。詳見 `plugins/prompt-toc/CHANGELOG.md` |
| `token-usage` | skill：統計 session 的 token 花在哪些行為上；單一 session 或近 N 天彙總 |

## 安裝（每台 Mac 各跑一次）

需要能存取此私有 repo 的 git 憑證（`gh auth login` 即可）。

```bash
claude plugin marketplace add chaoi-dannylin/claude-plugins
# 若裝過 Wes 原版 prompt-toc，先停用，兩份同名不能同時啟用
claude plugin uninstall prompt-toc@weskao-agent-plugins
claude plugin install prompt-toc@chaoi-claude-plugins
claude plugin install token-usage@chaoi-claude-plugins
```

裝完重開 Claude Code（或在 session 內 `/reload-plugins`）。

## 更新

改完 push 後，各台跑：

```bash
claude plugin marketplace update chaoi-claude-plugins
claude plugin update prompt-toc@chaoi-claude-plugins
claude plugin update token-usage@chaoi-claude-plugins
```

## 開發

- prompt-toc 測試：`claude plugin test plugins/prompt-toc`；`python3 -m unittest`（3.9 起） 跑 `plugins/prompt-toc/scripts/test_scan.py`
- 改版記得同步升 `plugins/<name>/.claude-plugin/plugin.json` 與 `.claude-plugin/marketplace.json` 的 version
