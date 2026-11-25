# 第一版檔案清單

完成一個檔案就把 `[ ]` 改成 `[x]`。路徑與格式是規劃時憑記憶寫的，外掛相關的格式以 Claude Code 官方文件為準。

技能專用的腳本放在各技能的 `scripts/` 下；跨技能共用的放在根目錄 `scripts/`。

## 外掛骨架

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `.claude-plugin/plugin.json` | 外掛定義 | 外掛能被 Claude Code 載入 |
| [ ] | `commands/init.md` | 專案初始化指令 | 執行後產生資料夾結構與 `project_profile.md` |
| [ ] | `hooks/hooks.json` | 掛鉤設定 | 兩支掛鉤腳本會被觸發 |
| [ ] | `hooks/guard_holdout.py` | 階段 7 前擋下 `data/holdout/` 的讀取 | 依狀態檔的階段正確放行或阻擋 |
| [ ] | `hooks/guard_sql.py` | 擋下非查詢的 SQL | 寫入與結構變更語句被擋；`SELECT` 放行 |

## 共用腳本

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `scripts/probe_env.py` | 偵測硬體與環境 | 輸出 GPU 型號、GPU 記憶體、CPU、記憶體、磁碟、兩個框架的 GPU 後端；支援 CUDA、MPS、僅 CPU 三種情況，其中 MPS 與 CPU 需實測，CUDA 標明未經實機驗證 |
| [ ] | `scripts/scaffold.py` | 建立專案資料夾結構 | 結構符合 SPEC 第 9 節；重複執行不破壞既有檔案 |
| [ ] | `scripts/state.py` | 讀寫狀態檔 | 更新前呼叫 `check_stage.py`，沒過則拒絕 |
| [ ] | `scripts/check_stage.py` | 驗證各階段的離開條件 | 涵蓋階段 0 到 8 與 B1 到 B3；失敗時指出缺什麼 |

## 子代理

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `agents/data-profiler.md` | 資料概況掃描 | 回傳精簡摘要，完整報告寫入檔案 |
| [ ] | `agents/leakage-reviewer.md` | 審查資料洩漏 | 能抓到評測集中注入的洩漏欄位 |
| [ ] | `agents/eval-reviewer.md` | 審查評估是否成立 | 檢查測試集使用次數、指標是否對應任務說明、結果是否好得不合理 |
| [ ] | `agents/finding-reviewer.md` | 審查探索發現 | 檢查是否可重現、是否有決策價值、是否為已知事項 |
| [ ] | `agents/debugger.md` | 訓練失敗排查 | 回傳原因與建議修正，不自行放寬檢查 |

## 範本

| 完成 | 路徑 | 用途 |
|---|---|---|
| [ ] | `templates/project_profile.md` | 硬體、環境、資料來源 |
| [ ] | `templates/task_brief.md` | 階段 0 任務說明 |
| [ ] | `templates/scope_brief.md` | B1 範圍說明 |
| [ ] | `templates/workflow_state.md` | 狀態檔 |
| [ ] | `templates/profile_report.md` | 資料概況報告與疑點清單 |
| [ ] | `templates/feature_list.md` | 特徵清單（來源與理由） |
| [ ] | `templates/findings.md` | 候選發現清單 |
| [ ] | `templates/progress.md` | 訓練進度檔 |
| [ ] | `templates/eval_report.md` | 評估報告 |
| [ ] | `templates/summary.md` | 一頁摘要 |
| [ ] | `templates/nn_config.yaml` | 神經網路超參數設定 |
| [ ] | `templates/finetune_config.yaml` | 微調設定 |

完成條件：每份範本的欄位足以讓對應的 `check_stage.py` 檢查通過與否。

## 技能：analysis-workflow（主流程）

| 完成 | 路徑 | 用途 |
|---|---|---|
| [ ] | `skills/analysis-workflow/SKILL.md` | 流程總覽、審核點、共用規則、何時讀哪個附檔 |
| [ ] | `skills/analysis-workflow/stages/0-problem.md` | 問題定義 |
| [ ] | `skills/analysis-workflow/stages/1-acquire.md` | 資料取得 |
| [ ] | `skills/analysis-workflow/stages/2-understand.md` | 資料理解 |
| [ ] | `skills/analysis-workflow/stages/3-route.md` | 分流（五條路徑） |
| [ ] | `skills/analysis-workflow/stages/4-validation.md` | 驗證設計 |
| [ ] | `skills/analysis-workflow/stages/5-features.md` | 清洗與特徵 |
| [ ] | `skills/analysis-workflow/stages/6-modeling.md` | 建模迴圈 |
| [ ] | `skills/analysis-workflow/stages/7-evaluation.md` | 評估與解讀 |
| [ ] | `skills/analysis-workflow/stages/8-delivery.md` | 交付 |

完成條件：主檔保持精簡；每個階段附檔寫明輸入、產出、檢查、是否需要使用者確認。

## 技能：data-access（資料取得）

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `skills/data-access/SKILL.md` | 取數規則，輸出統一為快照加來源紀錄 | 四種來源的輸出格式一致 |
| [ ] | `skills/data-access/sources/csv-excel.md` | 檔案來源 | |
| [ ] | `skills/data-access/sources/rdbms.md` | 關聯式資料庫 | |
| [ ] | `skills/data-access/sources/warehouse.md` | 雲端資料倉儲 | 涵蓋 BigQuery、Snowflake、Redshift；檔案內標明未經實際連線驗證 |
| [ ] | `skills/data-access/sources/api.md` | API | |
| [ ] | `skills/data-access/scripts/estimate_size.py` | 估計筆數與容量，建議路徑 | 回傳全量載入、抽樣、資料庫端彙總三者之一 |
| [ ] | `skills/data-access/scripts/snapshot.py` | 匯出 Parquet 快照與來源紀錄 | 快照設為唯讀；紀錄含查詢語法、時間、筆數 |

## 技能：data-profiling（資料理解）

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `skills/data-profiling/SKILL.md` | 資料概況流程；可單獨使用 | 不走完整流程也能呼叫 |
| [ ] | `skills/data-profiling/scripts/profile.py` | 表格資料概況 | 欄位型態、缺失、分布、異常、重複、與目標的關係 |
| [ ] | `skills/data-profiling/scripts/profile_media.py` | 影像與文字概況 | 影像尺寸、文字長度、類別分布、重複樣本 |

## 技能：data-exploration（探索模式）

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `skills/data-exploration/SKILL.md` | B1 到 B3 的流程 | 產出是假設，銜接到階段 0 |
| [ ] | `skills/data-exploration/scripts/scan.py` | 系統性掃描 | 關聯、分群差異、趨勢斷點、異常；開始前切出保留資料 |
| [ ] | `skills/data-exploration/scripts/replicate.py` | 在保留資料上重現發現 | 無法重現的發現不列入清單 |
| [ ] | `skills/data-exploration/reference/known_facts.md` | 使用者已知事項 | 有新增挑選與淘汰理由的格式 |

## 技能：notebook

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `skills/notebook/SKILL.md` | 結構規範、以 `.py` 編輯、執行方式 | |
| [ ] | `skills/notebook/scripts/run_notebook.py` | 從頭完整執行 notebook | 任一儲存格失敗時回報位置與錯誤 |

## 技能：model-training（模型訓練）

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `skills/model-training/SKILL.md` | 共用規則：基準先行、防洩漏、實驗紀錄、停止條件、過夜機制 | |
| [ ] | `skills/model-training/tabular.md` | 樹模型 | |
| [ ] | `skills/model-training/neural.md` | 神經網路（兩個框架） | 含早停、混合精度、與樹模型比較的要求 |
| [ ] | `skills/model-training/timeseries.md` | 時間序列 | 含依時間切分、回測、簡單基準 |
| [ ] | `skills/model-training/vision.md` | 影像微調 | 含預訓練模型選擇、資料增強、依來源切分 |
| [ ] | `skills/model-training/text.md` | 文字微調 | 含長度分布與截斷策略 |
| [ ] | `skills/model-training/scripts/split.py` | 切分並封存測試集 | 支援隨機、分層、依群組 |
| [ ] | `skills/model-training/scripts/split_time.py` | 依時間切分 | 測試集時間晚於訓練集 |
| [ ] | `skills/model-training/scripts/smoke_test.py` | 小樣本跑通整條管線 | 失敗時不得啟動正式訓練 |
| [ ] | `skills/model-training/scripts/train.py` | 樹模型訓練 | 背景執行、檢查點、續跑、進度檔 |
| [ ] | `skills/model-training/scripts/train_torch.py` | PyTorch 訓練 | 同上；後端由設定檔決定 |
| [ ] | `skills/model-training/scripts/train_tf.py` | TensorFlow 訓練 | 同上；介面與 PyTorch 版一致 |
| [ ] | `skills/model-training/scripts/find_batch_size.py` | 依可用記憶體找批次大小 | 回傳不會記憶體不足的最大值 |
| [ ] | `skills/model-training/scripts/gpu_monitor.py` | GPU 使用狀況寫入進度檔 | MPS 實測通過；CUDA 有實作但標明未經實機驗證；無 GPU 時不報錯 |
| [ ] | `skills/model-training/scripts/lag_features.py` | 滯後特徵 | 不使用未來資訊 |
| [ ] | `skills/model-training/scripts/backtest.py` | 回測 | 滾動或擴展視窗 |
| [ ] | `skills/model-training/scripts/finetune_torch.py` | PyTorch 微調 | 背景執行、檢查點、續跑 |
| [ ] | `skills/model-training/scripts/finetune_tf.py` | TensorFlow 微調 | 同上 |
| [ ] | `skills/model-training/scripts/dataloaders/image.py` | 影像資料載入 | |
| [ ] | `skills/model-training/scripts/dataloaders/text.py` | 文字資料載入 | |

## 評測集

| 完成 | 路徑 | 用途 | 完成條件 |
|---|---|---|---|
| [ ] | `evals/build_datasets.py` | 載入公開資料集、注入問題、產生合成資料、灌入 SQLite | 可重現（固定種子） |
| [ ] | `evals/tasks.yaml` | 每個任務的問題、資料、通過條件、所屬里程碑 | 約 20 個任務，涵蓋 SPEC 第 12 節所有加工方式 |
| [ ] | `evals/run_evals.py` | 執行評測並彙整結果 | 可只跑指定里程碑的任務 |
| [ ] | `evals/rubric.md` | 評分標準 | |

## 總計

共 76 個檔案：6 個技能主檔、19 個技能附檔、29 支 Python 腳本（含掛鉤、資料載入模組、評測腳本）、5 個子代理、12 份範本、2 個評測設定檔，以及外掛定義、指令、掛鉤設定各 1 個。
