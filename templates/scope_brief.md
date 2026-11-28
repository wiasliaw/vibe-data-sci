# Scope brief (exploration mode)

Output of B1. The user gives the data, the domain background, the known facts and the outcome column of interest, and gives no specific hypothesis. B2 starts only after the user confirms. `scan.py` reads the machine-readable block at the end; its content must match the text above.

## Data

[TO FILL] What the data is, where it comes from, what a row represents, the time range it covers.

## Outcome of interest

[TO FILL] The outcome column, and what the user wants to learn about it.

## Domain background

[TO FILL] The background the user gave, and which decisions a finding can change.

## Known facts

Known facts are recorded in `known_facts.md` at the project root. Findings that are the same as a known fact are not in the list.

## Columns excluded from the scan

[TO FILL] Identifiers, columns produced only after the fact, columns the user asks to exclude; write `none` when there are none.

## Machine-readable block

<!-- vds-scope:begin -->
```json
{
  "data": "[TO FILL: data/raw/<name>.parquet]",
  "outcome": "[TO FILL: outcome column]",
  "time_column": null,
  "group_column": null,
  "exclude_columns": [],
  "decisions_affected": ["[TO FILL]"]
}
```
<!-- vds-scope:end -->
