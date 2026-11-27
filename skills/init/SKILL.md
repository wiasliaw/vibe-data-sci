---
name: init
description: Set up a vibe-data-sci analysis project in the current folder. Detects the hardware and the GPU backend of PyTorch and TensorFlow, creates the project folders, writes project_profile.md and the project settings. Use when the user runs /vibe-data-sci:init, or asks for data analysis or modeling in a folder that has no project_profile.md. Run it again after the hardware, the Python environment or the plugin version changes.
---

# 初始化專案

在使用者的分析資料夾（目前的工作目錄）建立 vibe-data-sci 專案。全部步驟用腳本完成，不要手動建立資料夾或改設定檔，因為 `.claude/settings.json` 受防護掛鉤保護，手動編輯會被擋。

## 步驟

1. **找出專案直譯器**。執行：

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/probe_env.py" --find-python --project .
   ```

   專案已有 `project_profile.md` 時，候選清單的第一個就是其中記錄的直譯器；沿用它，除非使用者要求更換。理由：換直譯器會讓之前的快照、模型與 notebook 在不同的環境中執行。其他情況選分數最高的那一個。分數為 0 或沒有 pandas、scikit-learn 時，停下來告訴使用者：建議用 `uv venv --python 3.12 .venv` 建環境並安裝 `pandas pyarrow scikit-learn statsmodels openpyxl jupytext nbclient ipykernel`，需要神經網路再加 `torch` 或 `"tensorflow>=2.18,<2.20" tensorflow-metal`。理由：TensorFlow 2.21 在 Apple Silicon 上裝了 `tensorflow-metal` 後無法匯入。不要自行安裝套件。

2. **偵測並寫入 `project_profile.md`**：

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/probe_env.py" --python <專案直譯器的絕對路徑> --project . --write
   ```

   它會在獨立的子程序中匯入 PyTorch 與 TensorFlow，匯入失敗時記錄原因，不會中止。CUDA 的偵測有實作但未經實機驗證，報告時要照實說。

3. **建立資料夾與專案設定**：

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/scaffold.py" --project .
   ```

   它建立 `data/raw`、`data/interim`、`data/holdout`、`notebooks`、`src`、`experiments`、`checkpoints`、`reports`、`logs`，以及狀態檔與兩份紀錄檔，並在 `.claude/settings.json` 寫入 `sandbox.enabled: false` 與外掛腳本的權限規則。重複執行不會覆寫既有檔案。

4. **資料來源**。使用者的訊息若已指出資料來源，記下來交給 data-access 技能；沒有就說明之後給檔案路徑或連線方式即可。資料庫帳號必須唯讀，這一點在取數時由 data-access 技能確認。

5. **回報**：用一頁摘要說明偵測到的 GPU 與記憶體、兩個框架各自的後端、專案直譯器、資料記憶體預算、建立了哪些資料夾，以及防護做了什麼、沒做什麼：

   - Claude Code 沙盒是關閉的（DECISIONS 106），理由是它的設定檔讓子程序看不到 GPU。agent 寫的程式改由執行器 `scripts/run.py` 在自己的沙盒中執行，那個沙盒可以用 GPU（DECISIONS 136）。
   - 掛鉤擋下工具與指令對 `data/holdout/`、狀態檔、兩份紀錄檔、`.claude/settings*.json` 的直接存取。
   - 測試集只能經由 `evaluate_holdout.py` 評估一次。
   - 不擋：腳本在程式內讀取的路徑，掛鉤看不到。不要說這些機制無法繞過。

## 注意

- 外掛更新後安裝路徑會改變，`permissions.allow` 的規則會失效，外掛腳本開始需要確認。這時重新執行本技能。
