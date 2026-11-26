---
name: data-exploration
description: Exploration mode (entry B) for a vibe-data-sci project - when the user has data but no specific question and wants to find unknown, decision-relevant patterns. Splits the data into scan, replication and confirmation sets, scans the scan set systematically, keeps only findings that replicate, filters known facts, and hands each finding the user picks to its own entry A flow that tests it on the sealed confirmation set. Use for "what patterns are in this data", "find something interesting", "explore this dataset".
---

# 探索模式（入口 B）

探索的產出是**假設**，不是結論（DECISIONS 11）。結論只能由入口 A 的流程在確認集上產生。

流程：B1 範圍定義（審核點）→ B2 探索掃描 → B3 挑選發現（審核點）→ 每個被挑選的發現各開一條入口 A 流程。審核點的規則與 analysis-workflow 技能相同：一頁摘要（做了什麼、發現什麼、需要你決定什麼），結束回合，用使用者回覆的 `prompt_id` 記錄確認。

`<py>` 是 `project_profile.md` 的專案直譯器。

## B1 範圍定義

1. `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py new-flow --entry B`，記下流程編號（`b1`）。
2. 複製 `${CLAUDE_PLUGIN_ROOT}/templates/scope_brief.md` 為 `scope_brief.md`，依使用者的話填寫：資料、在意的結果欄位、領域背景、會受影響的決策、不納入掃描的欄位。不要替使用者提出假設。
3. 複製 `${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/reference/known_facts.md` 為專案根目錄的 `known_facts.md`（已存在就沿用），把使用者說的已知事項寫進去。
4. 登記兩個檔案（`state.py add-artifact`），給審核摘要，等確認，`advance`。

## B2 探索掃描

1. 取數與概況：依 data-access 與 data-profiling 技能，產生快照與概況報告，登記到 B2。
2. **先切三份，才看資料的關聯**：

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/scripts/scan.py split --flow <流程> --snapshot data/raw/<名稱>.parquet [--dedupe]
   ```

   掃描集 40%、重現集 30%、確認集 30%（範圍說明有 `group_column` 時依群組切）。確認集封存在 `data/holdout/<流程>/confirm.parquet`，入口 B 全程不得讀取。理由：掃描集與重現集都已被看過；若之後從同一份資料切測試集，測試集會與產生假設的資料重疊，結論不成立（DECISIONS 35）。
3. 掃描（只讀掃描集）：`<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/scripts/scan.py scan --flow <流程>`。它檢定數值欄位的相關、每個類別的平均差異、時間上的水準變化、類別與數值高分位的交互作用，全部檢定一起做偽發現率控制（Benjamini-Hochberg，q < 0.05）。理由：掃很多種切法，總會有幾個看起來顯著。
4. 重現（只讀重現集）：`<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/scripts/replicate.py --flow <流程>`。方向相同、效果至少一半、q < 0.05 才算重現；其他的只留在 `findings.json` 的 `dropped`，不得列入清單，也不得以「可能是真的」為由加回。
5. 補上 `reports/<流程>/findings.md` 每條發現的（待填）：這會改變什麼決策；是否只是已知事項（對照 `known_facts.md`）或資料製程造成的假象。互相重複的發現（同一件事的不同切法）合併說明。
6. 把審查交給 `finding-reviewer` 子代理。它寫 `reports/<流程>/finding_review.md`，結論「結論：通過」才進入 B3；它建議淘汰的發現，在清單中標明並說明理由。
7. 登記 `findings.md`、`finding_review.md`，`advance`。

## B3 挑選發現

1. 審核摘要列出重現的發現（編號、一句話、效果大小、可信程度、決策價值、審查意見），請使用者挑選並說明理由。
2. 使用者回覆後，記錄確認。每個被挑選的發現：
   - `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py new-flow --entry A --parent <B 流程>`，記下子流程編號。
   - 為子流程寫 `task_brief_<子流程>.md`（範本 `templates/task_brief.md`），目標是在確認集上檢驗這個發現，限制段寫明「測試集是父流程的確認集」。
   - `state.py note --flow <子流程> --text "來自 <B 流程> 的 <發現編號>：<一句話>"`。
3. 把挑選與淘汰的理由寫進 `known_facts.md` 的「挑選與淘汰紀錄」，格式見參考檔。理由：下次探索時，同類發現就能被過濾。
4. `advance` B 流程到 `done`。之後每條子流程照 analysis-workflow 技能從階段 0 開始；階段 1、2 可以登記父流程已有的快照與概況報告；**階段 4 一律用** `<py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/split.py --flow <子流程> --from-parent`，以父流程的確認集當測試集，不重新切分。描述型的發現（相關、組間差異）走 `analysis` 路徑：寫 `src/analyze.py`，階段 7 在確認集上重算同一個估計值（DECISIONS 134），不必為了使用確認集改成建模任務。確認集太小時（例如少於 500 列，或關心的子群少於 50 列），停下來請使用者提供新資料。

## 附檔

- `reference/known_facts.md`：已知事項與挑選紀錄的格式。
