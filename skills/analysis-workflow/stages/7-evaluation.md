# 階段 7：評估與解讀

**輸入**：最佳模型、實驗紀錄。**產出**：測試集結果、評估報告、評估審查。**審核點**：是。

## 做法

1. 評估一次：

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/scripts/evaluate_holdout.py --flow <流程>
   ```

   它計算任務說明的主要指標與 `additional_metrics`，並在作業系統沙盒（`sandbox-exec`）中先用開發集試跑 `src/predict.py`，通過才讀測試集，然後寫 `logs/holdout_access.jsonl` 與 `reports/<流程>/test_metrics.json`。第二次呼叫一律拒絕。試跑失敗時測試集沒有被用到，修好 `src/predict.py` 再呼叫。純分析路徑沒有測試集，跳過這一步。入口 B 挑出的純分析子流程例外（DECISIONS 134）：同一個指令在沙盒中對開發集試跑 `src/analyze.py`，再對確認集執行一次，依任務說明的 `estimate`、`direction`、`success_threshold` 判定發現是否確認；輸出同時列出開發集與確認集的估計值。
2. 寫 `reports/<流程>/eval_report.md`（範本 `templates/eval_report.md`）。測試集的數字照抄 `evaluate_holdout.py` 的輸出，並與基準、交叉驗證、成功標準比較。神經網路與樹模型都有時並列比較（SPEC 8）。
3. 把審查交給 `eval-reviewer` 子代理。它寫 `reports/<流程>/eval_review.md`，結論是下列三者之一：
   - `結論：通過`
   - `結論：不通過（報告問題）`：只改報告，不重新評估，再審一次。
   - `結論：不通過（流程問題）`：洩漏、切分錯誤、指標不對。測試集已經用掉，**不得回到階段 6 後再評估一次**。停下來向使用者回報問題與證據，請使用者在兩者之間決定：取得新資料；或重新切分，並在報告中標明測試集已污染（DECISIONS 36）。
4. 審查通過後給審核摘要，等使用者回覆，記錄確認，`advance`。

使用者在審核點指出流程問題時，同第 3 步的「流程問題」處理：不重新評估，停下來請使用者決定。

## 檢查（`evaluated_once_and_reviewed`）

`evaluate_holdout.py` 對這個流程剛好成功執行一次（純分析路徑必須為零次；入口 B 的純分析子流程也是剛好一次）；評估報告完整且寫出測試集的數值；評估審查結論為通過且晚於報告；有使用者確認。
