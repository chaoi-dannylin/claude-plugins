# 開發常用指令：make help
# Python 測試用最舊的 python3 跑（macOS 內建 3.9），插件執行時抓到的往往就是它
PY ?= $(shell [ -x /usr/bin/python3 ] && echo /usr/bin/python3 || echo python3)
MARKET := chaoi-claude-plugins
PLUGINS := prompt-toc token-usage
# 檔名帶兩個插件的版本：claude-plugins-toc0.10.1-usage0.2.0.zip
ver = $(shell $(PY) -c "import json;print(json.load(open('plugins/$(1)/.claude-plugin/plugin.json'))['version'])")
ZIP := dist/claude-plugins-toc$(call ver,prompt-toc)-usage$(call ver,token-usage).zip

.PHONY: help test check zip update clean

help: ## 列出指令
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  make %-8s %s\n", $$1, $$2}'

test: ## 跑全部測試（prompt-toc mod、scan.py、token-usage）
	claude plugin test plugins/prompt-toc
	cd plugins/prompt-toc/scripts && $(PY) -m unittest -q
	cd plugins/token-usage/skills/token-usage/scripts && $(PY) -m unittest -q

check: test ## 測試＋市集驗證＋版本一致檢查（push 前跑）
	claude plugin validate .
	$(PY) tools/check_versions.py

zip: ## 打包已 commit 的內容到 dist/（檔名帶兩個插件版本），給沒有 repo 權限的人本機安裝
	@git diff --quiet HEAD || echo "注意：有未 commit 的改動，zip 只含 HEAD"
	@mkdir -p dist
	git archive --format=zip --prefix=claude-plugins/ -o $(ZIP) HEAD
	@echo $(ZIP)

update: ## push 後更新本機已裝的插件（之後 /reload-plugins）
	claude plugin marketplace update $(MARKET)
	@for p in $(PLUGINS); do claude plugin update $$p@$(MARKET); done

clean: ## 清掉 __pycache__ 與 dist/
	find . -name __pycache__ -prune -exec rm -rf {} +
	rm -rf dist
