---
name: notebook
description: Write and run Jupyter notebooks for a vibe-data-sci project - edit them as jupytext percent-format .py files, run them from a fresh interpreter top to bottom, and fix the first failing cell. Use for stage 8 delivery, and whenever the user wants a notebook that reproduces an analysis.
---

# Notebook

## 結構規範

- 以 `.py` 編輯（jupytext percent 格式，`# %%` 分隔儲存格，`# %% [markdown]` 為文字儲存格），不直接改 `.ipynb` 的 JSON。理由：JSON 容易改壞，差異也難審。
- 檔名依階段或流程：交付用 `notebooks/<流程>_delivery.py`，探索用 `notebooks/<階段編號>_<主題>.py`。
- 第一個儲存格放匯入與種子；資料路徑用相對於專案根目錄的路徑。
- 不得出現 `holdout`，也不得讀 `data/holdout/`。測試集結果讀 `reports/<流程>/test_metrics.json`。理由：notebook 重跑時不能再次使用測試集。
- 長時間的訓練不要放在 notebook，載入 `checkpoints/` 的模型即可。

## 執行

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/notebook/scripts/run_notebook.py notebooks/<名稱>.py
```

它把 `.py` 轉成 `.ipynb`，在全新的直譯器中從第一個儲存格依序執行，保存輸出，並寫 `logs/notebook_<名稱>.json`。失敗時回報第幾個儲存格、前幾行、錯誤名稱與訊息。修改 `.py` 後再執行，直到成功。

執行引擎是 IPython 的 `InteractiveShell`，不是 Jupyter 核心。理由：Claude Code 沙盒開啟時禁止核心需要的本機埠與 Unix socket（DECISIONS 89、108）。magic 指令、`display()`、表格與 matplotlib 圖都可以用；需要 Jupyter 核心才有的功能（互動元件）不支援。

交付前一定要從頭執行一次，因為殘留的核心狀態會讓 notebook 看起來能跑、實際上不能重現。
