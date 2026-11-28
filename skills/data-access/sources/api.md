# HTTP API

Status: only the reading of a JSON response is tested, and only with a local server; there is no end-to-end verification against an external API (SPEC 12).

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type api --location "https://api.example.com/v1/items?since=2025-01-01" --json-path data.items --header-env "Authorization=API_TOKEN"
```

- `snapshot.py` sends one GET, and the response must be JSON; `--json-path` points to the list of records (for example `data.items`), and nested fields are flattened into names like `a.b`.
- The authentication header is read from an environment variable: `--header-env "<header name>=<environment variable>"`. Do not put the token in the URL or in the command.
- When you need pagination, take one snapshot per page (the name plus the page number), merge them in the stage 5 pipeline, and write the pagination method in `--note`. Reason: one snapshot matches one reproducible request.
- The API is read-only. Do not send any request other than GET to the API.
