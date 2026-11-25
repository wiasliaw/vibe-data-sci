# HTTP API

狀態：只用本機伺服器測過 JSON 回應的讀取，沒有對外部 API 做端到端驗證（SPEC 12）。

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type api --location "https://api.example.com/v1/items?since=2025-01-01" --json-path data.items --header-env "Authorization=API_TOKEN"
```

- `snapshot.py` 送出一次 GET，回應必須是 JSON；`--json-path` 指到紀錄清單（例如 `data.items`），巢狀欄位以 `a.b` 的名稱攤平。
- 認證標頭從環境變數讀取：`--header-env "<標頭名稱>=<環境變數>"`。權杖不要寫在 URL 或指令中。
- 需要分頁時，每一頁各取一份快照（名稱加頁碼），在階段 5 的管線中合併，並在 `--note` 寫明分頁方式。理由：一份快照對應一次可重現的請求。
- API 只能讀取。不要對 API 送出 GET 以外的請求。
