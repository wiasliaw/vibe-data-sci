---
name: init
description: Set up a vibe-data-sci analysis project in the current folder. Detects the hardware and the GPU backend of PyTorch and TensorFlow, creates the project folders, writes project_profile.md and the sandbox settings that seal the holdout set. Use when the user runs /vibe-data-sci:init, or asks for data analysis or modeling in a folder that has no project_profile.md. Run it again after the hardware, the Python environment or the plugin version changes.
---

# 初始化專案

在使用者的分析資料夾（目前的工作目錄）建立 vibe-data-sci 專案。全部步驟用腳本完成，不要手動建立資料夾或改設定檔，因為 `.claude/settings.json` 受防護掛鉤保護，手動編輯會被擋。

## 步驟

1. **找出專案直譯器**。執行：

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/probe_env.py" --find-python --project .
   ```

   選分數最高的那一個。分數為 0 或沒有 pandas、scikit-learn 時，停下來告訴使用者：建議用 `uv venv --python 3.12 .venv` 建環境並安裝 `pandas pyarrow scikit-learn statsmodels openpyxl jupytext nbclient ipykernel`，需要神經網路再加 `torch` 或 `"tensorflow>=2.18,<2.20" tensorflow-metal`。理由：TensorFlow 2.21 在 Apple Silicon 上裝了 `tensorflow-metal` 後無法匯入。不要自行安裝套件。

2. **偵測並寫入 `project_profile.md`**：

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/probe_env.py" --python <專案直譯器的絕對路徑> --project . --write
   ```

   它會在獨立的子程序中匯入 PyTorch 與 TensorFlow，匯入失敗時記錄原因，不會中止。CUDA 的偵測有實作但未經實機驗證，報告時要照實說。

3. **建立資料夾與沙盒設定**：

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/scaffold.py" --project .
   ```

   它建立 `data/raw`、`data/interim`、`data/holdout`、`notebooks`、`src`、`experiments`、`checkpoints`、`reports`、`logs`，以及狀態檔與兩份紀錄檔，並把沙盒設定合併進 `.claude/settings.json`。重複執行不會覆寫既有檔案。

4. **資料來源**。使用者的訊息若已指出資料來源，記下來交給 data-access 技能；沒有就說明之後給檔案路徑或連線方式即可。資料庫帳號必須唯讀，這一點在取數時由 data-access 技能確認。

5. **回報**：用一頁摘要說明偵測到的 GPU 與記憶體、兩個框架各自的後端、專案直譯器、資料記憶體預算、建立了哪些資料夾，以及沙盒設定做了什麼：

   - Bash 與它的子程序不能讀 `data/holdout/`，也不能寫 `data/raw/`、`data/holdout/`、狀態檔與兩份紀錄檔。
   - 外掛自己的 `state.py`、`snapshot.py`、`estimate_size.py`、`split.py`、`evaluate_holdout.py` 等腳本列在 `excludedCommands`，在沙盒外執行。
   - 這些設定擋什麼、不擋什麼：掛鉤看不到腳本內部讀取的路徑，沙盒才擋得到；沙盒不擋內建的 `Read` 工具，掛鉤才擋得到。不要說這些機制無法繞過。

## 注意

- 外掛更新後安裝路徑會改變，`excludedCommands` 裡的路徑會失效，外掛腳本寫 `data/raw/` 時會出現 `PermissionError`。這時重新執行本技能。
- 執行外掛腳本時，指令必須與 `excludedCommands` 的寫法完全一致：`python3 <外掛路徑>/scripts/state.py ...`，或 `<專案直譯器的絕對路徑> <外掛路徑>/skills/.../xxx.py ...`。前面加 `cd`、後面接管線或 `&&`，整條指令都會留在沙盒內。
