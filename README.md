# vibe-data-sci

個人用的資料科學 agent 外掛（Claude Code plugin）。目標是自動完成資料分析與建模工作的 80-90%，人只在少數審核點做決定。

流程由狀態檔與掛鉤（hook）控制：階段檢查沒過不能前進，審核點必須引用使用者的訊息才算確認，測試集只經由一支評估腳本使用，且只評估一次。每條規則擋什麼、不擋什麼，見「防護」一節。

## 安裝

需求：

- Claude Code
- 系統的 `python3`（3.9 以上）。掛鉤與狀態腳本只用標準函式庫
- 一個分析用的 Python 環境。建議 Python 3.12：

  ```sh
  uv venv --python 3.12 .venv
  uv pip install --python .venv/bin/python pandas pyarrow scikit-learn statsmodels openpyxl jupytext nbclient ipykernel
  # 神經網路（擇一或兩者）
  uv pip install --python .venv/bin/python torch torchvision transformers
  uv pip install --python .venv/bin/python "tensorflow>=2.18,<2.20" tensorflow-metal keras-hub
  ```

  TensorFlow 2.21 在 Apple Silicon 上裝了 `tensorflow-metal` 後無法匯入，所以限定 2.18 到 2.19。

載入外掛：

```sh
claude --plugin-dir <這個儲存庫的路徑>
```

## 使用

1. 在分析資料夾開啟 Claude Code（帶 `--plugin-dir`）。
2. 執行 `/vibe-data-sci:init`。它偵測硬體與兩個框架的後端，寫入 `project_profile.md`，建立資料夾與 `.claude/settings.json`。
3. 描述你的問題，或要求探索資料：
   - 入口 A（有明確問題）：例如「用 data/customers.csv 預測哪些客戶會流失」。流程從階段 0 走到階段 8。
   - 入口 B（探索模式）：例如「這份銷售資料有什麼值得注意的」。流程走 B1 到 B3，產出候選發現；你挑選的發現各自進入一條入口 A 流程，在封存的確認集上檢驗一次。描述型的發現走純分析路徑，在確認集上重算同一個估計值。
4. agent 在審核點停下，給一頁摘要：做了什麼、發現什麼、需要你決定什麼。回覆後流程才繼續。
   - 入口 A 的審核點：階段 0（問題定義）、2（資料概況）、7（測試集評估）
   - 入口 B 另加 B1 與 B3
   - 你可以明確把一個審核點的選擇交給 agent（DECISIONS 110、133）
5. 交付物在 `reports/`（評估報告、摘要）與 `notebooks/`（可從頭重跑的 notebook）。

過夜訓練只在互動式對話中執行，對話必須保持開啟。訓練中斷時，用檢查點續跑。不得在 `claude -p` 中跑過夜訓練，因為無人值守的對話中背景 Bash 最多 2 小時就會被終止。

## 外掛內容

| 位置 | 內容 |
|---|---|
| `skills/` | `init`、`data-access`、`data-profiling`、`analysis-workflow`、`model-training`、`notebook`、`data-exploration` |
| `agents/` | `data-profiler`、`leakage-reviewer`、`eval-reviewer`、`debugger`、`finding-reviewer` |
| `hooks/` | `guard_holdout.py`、`guard_sql.py`、`guard_state.py`、`log_prompt.py` |
| `scripts/` | 狀態檔（`state.py`）、階段檢查（`check_stage.py`）、環境偵測、專案建立、測試集評估 |
| `templates/` | 各階段產出的範本 |
| `evals/` | 評測任務、評分標準、執行器 `run_evals.py` |

規格與決策紀錄在 `docs/`：`SPEC.md`、`MANIFEST.md`、`MILESTONES.md`、`DECISIONS.md`。

## 防護：擋什麼、不擋什麼

| 規則 | 擋 | 不擋 |
|---|---|---|
| 階段 7 之前不得讀取測試集 `data/holdout/` | 工具與殼層指令的直接存取（`guard_holdout.py`）。測試集只能經由 `evaluate_holdout.py` 評估一次，評估在 macOS `sandbox-exec` 中執行 `src/predict.py` | agent 寫的腳本在程式內讀取測試集 |
| `data/raw/` 不得修改 | 檔案設為唯讀 | 改回寫入權限後的修改 |
| SQL 只能是查詢 | `snapshot.py` 以唯讀模式連線；`guard_sql.py` 擋下指令中直接出現的非 `SELECT` 語句與資料庫命令列工具 | 資料庫帳號本身不是唯讀時，腳本在程式內執行的寫入 |
| 階段檢查沒過不能前進 | `state.py` 前進前呼叫 `check_stage.py`；`guard_state.py` 擋下對狀態檔的直接寫入 | agent 寫的腳本在程式內寫入 `logs/workflow_state.json` |
| 測試集只評估一次 | `evaluate_holdout.py` 先寫存取紀錄，已有紀錄時拒絕；`guard_state.py` 擋下對 `logs/holdout_access.jsonl` 的直接寫入 | agent 寫的腳本在程式內刪改存取紀錄 |
| 防護設定不得被改掉 | `guard_state.py` 擋下 `Edit`、`Write` 與殼層指令對 `.claude/settings*.json`、外掛目錄的直接寫入 | agent 寫的腳本在程式內寫入這些檔案 |
| 審核點必須由使用者確認 | `log_prompt.py` 記錄使用者訊息；`state.py` 只接受引用已記錄訊息的確認 | agent 寫的腳本在程式內寫入 `logs/user_prompts.jsonl` |

Claude Code 沙盒是關閉的（DECISIONS 106），因為沙盒內看不到 GPU。所以上表「不擋」欄的間接存取沒有作業系統層級的阻擋。

## 已知限制

未驗證的項目：

- **CUDA 路徑**：程式支援 CUDA，但只在 Apple Silicon（MPS）上實測過。CUDA 相關程式只經過程式審查。
- **雲端資料倉儲**：BigQuery、Snowflake、Redshift 的取數規則依官方文件寫成，未經實際連線驗證。
- **API 來源**：取數規則依官方文件寫成，未經端到端驗證。
- **Linux 上的測試集評估**：`evaluate_holdout.py` 在 Linux 用 `bwrap` 隔離，未經實測。
- **超過 2 小時的過夜訓練**：評測在 `claude -p` 中執行，訓練時間短。過夜訓練的喚醒只在互動式對話中實測過一次（M0）。
- **模型判定的評分**：`evals/rubric.md` 的 `judge` 檢查已實作規則，但沒有任務使用。

其他限制：

- **Apple Silicon 上的 TensorFlow 用 CPU**。`tensorflow-metal` 1.2.0 在圖模式下算出錯誤的結果。`probe_env.py` 只在 GPU 與 CPU 結果一致時才讓 TensorFlow 用 GPU（DECISIONS 111）。
- **沙盒關閉**。見上一節「不擋」欄。
- **神經網路訓練腳本沒有類別權重（class weight）選項**。`train_torch.py`、`train_tf.py` 不支援；類別加權只能用在 `train.py` 的 scikit-learn 模型（經由 `--params` 傳入 `class_weight`）。
- **階段 7 只評估交叉驗證最佳的那一輪**。`evaluate_holdout.py` 沒有指定輪次的參數。基準模型分數最高時，測試集評估的是基準模型，神經網路或微調模型只有交叉驗證分數。
- **部分門檻在評測資料上調整過**。真實資料上的表現要等真實任務加入評測集才知道。
- **不做**：音訊模型（排在 1.1 版）、影像與文字從零設計架構、多人協作、模型部署。
- **大查詢門檻**未實作。`estimate_size.py` 只決定資料路徑（全量、抽樣、資料庫端彙總），不因查詢成本停下來問你。

## 評測

```sh
python evals/build_datasets.py            # 建立評測資料
python evals/run_evals.py --list          # 列出任務
python evals/run_evals.py --milestone M4  # 執行一個里程碑的任務
```

`run_evals.py` 用 `claude -p --plugin-dir` 在全新的專案資料夾中執行每個任務，以預寫的回覆回答審核點，再用程式判定通過條件（`evals/rubric.md`）。沒通過的任務重跑一次，第二次才通過記為「不穩定」，不算通過。

最近一次的全部評測結果與每個任務的使用者介入次數，見 `docs/MILESTONES.md` 的 M8 完成紀錄。
