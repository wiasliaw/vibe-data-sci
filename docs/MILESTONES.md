# 里程碑

第一版是一次交付，但開發有內部順序，因為後面的東西依賴前面的。每個里程碑結束都要跑評測，沒通過不往下走。

完成後把 `[ ]` 改成 `[x]`，並在「完成紀錄」寫日期與評測結果。

---

## [ ] M0 確認格式與環境

- 查 Claude Code 官方文件，確認外掛、指令、技能、子代理、掛鉤的檔案格式與目錄結構
- 與 `docs/MANIFEST.md` 的路徑比對，有差異就修正清單，並記到 `docs/DECISIONS.md`
- 確認掛鉤能否攔截檔案讀取與指令執行（`guard_holdout.py`、`guard_sql.py` 的做法取決於此）；若做不到，提出替代方案並問使用者
- 確認開發機器的 Python 環境

**驗收**：`docs/MANIFEST.md` 的路徑與官方格式一致；掛鉤的可行性有明確結論。

完成紀錄：

---

## [ ] M1 骨架

- `.claude-plugin/plugin.json`
- `scripts/state.py`、`scripts/check_stage.py`
- `hooks/hooks.json`、`hooks/guard_holdout.py`、`hooks/guard_sql.py`
- `templates/workflow_state.md`

**驗收**：外掛可載入；用假的狀態檔測試，檢查沒過時狀態無法前進；兩支掛鉤正確放行與阻擋。

完成紀錄：

---

## [ ] M2 評測集

- `evals/` 四個檔案
- 資料集可下載、可加工、可重現

先做評測集的理由：後面每個里程碑都需要它來驗收。

**驗收**：`build_datasets.py` 能產生所有任務的資料；`run_evals.py` 能列出任務並依里程碑篩選（此時任務會失敗，屬正常）。

完成紀錄：

---

## [ ] M3 初始化、資料取得、資料理解

- `commands/init.md`、`scripts/probe_env.py`、`scripts/scaffold.py`、`templates/project_profile.md`
- `data-access` 技能全部
- `data-profiling` 技能全部、`agents/data-profiler.md`
- 相關範本

**驗收**：`init` 在開發機器上正確偵測硬體與 GPU 後端；CSV 與 SQLite 兩條取數路徑通過評測；注入的髒資料出現在疑點清單中；大資料任務走抽樣路徑。

完成紀錄：

---

## [ ] M4 表格流程走通階段 0 到 8

- `analysis-workflow` 技能全部
- `model-training` 的 `SKILL.md`、`tabular.md`、`split.py`、`smoke_test.py`、`train.py`
- `notebook` 技能全部
- `agents/leakage-reviewer.md`、`agents/eval-reviewer.md`、`agents/debugger.md`
- 相關範本

**驗收**：表格分類、表格迴歸、純分析三類任務通過評測；注入的洩漏欄位被抓到並排除；測試集只被使用一次；交付的 notebook 能從頭重跑；三個審核點都有停下來。

完成紀錄：

---

## [ ] M5 神經網路與過夜機制

- `neural.md`、`train_torch.py`、`train_tf.py`、`find_batch_size.py`、`gpu_monitor.py`、`templates/nn_config.yaml`
- 背景執行、檢查點、續跑、進度檔在三支訓練腳本都要到位

**驗收**：兩個框架各自通過神經網路任務；報告中神經網路與樹模型並列比較；訓練中途強制中斷後能從檢查點續跑；開跑前的記憶體試跑會擋下過大的批次。

完成紀錄：

---

## [ ] M6 時間序列、影像、文字

- `timeseries.md`、`split_time.py`、`lag_features.py`、`backtest.py`
- `vision.md`、`text.md`、`finetune_torch.py`、`finetune_tf.py`、`dataloaders/`、`templates/finetune_config.yaml`
- `profile_media.py`
- `stages/3-route.md` 補齊五條路徑

**驗收**：時間序列任務依時間切分且與簡單基準比較；影像與文字任務以微調完成，同來源樣本沒有跨切分；兩個框架各自通過。

完成紀錄：

---

## [ ] M7 探索模式

- `data-exploration` 技能全部、`agents/finding-reviewer.md`
- `templates/scope_brief.md`、`templates/findings.md`

**驗收**：合成資料中植入的模式被找回；清單中沒有無法在保留資料上重現的發現；被挑選的發現能正確銜接到階段 0。

完成紀錄：

---

## [ ] M8 全部評測與收尾

- 全部評測任務跑一遍，修到通過
- 記錄每個任務的使用者介入次數
- 更新 `README.md`：安裝方式、使用方式、已知限制（須列出未驗證項目：CUDA 路徑、雲端資料倉儲、API）

**驗收**：全部評測通過，或未通過的項目有明確說明與使用者的處置決定；`docs/MANIFEST.md` 全部勾選。

完成紀錄：

---

## 第一版之後

- 1.1：音訊模型
- 持續：擴充評測集（加入使用者的真實任務）；把使用者的挑選與修正理由累積回參考資料
- 接上真實帳號後，驗證雲端資料倉儲與 API 兩種來源
- 有 NVIDIA 顯示卡的機器時，驗證 CUDA 路徑
- 大查詢門檻（估計掃描量，超過門檻先問使用者）
