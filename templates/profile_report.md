# Data profile: {{name}}

`profile.py` drafts this report, and data-profiler fills in the sections marked "TO FILL". The stage 2 check requires: no section left to fill; every suspicion id the script found stays in the suspicion list.

## Source

{{source}}

Size: {{rows}} rows, {{columns}} columns; fully duplicated rows: {{duplicates}}.

## What a row represents

[TO FILL] The unit of one row (one patient, one order, one day), whether the same entity can have several rows, and the time range the data covers.

## Columns

| Column | Type | Missing | Distinct | Summary | Meaning |
|---|---|---|---|---|---|
{{column_table}}

## Relation to the target

{{target_section}}

## Suspicions

| ID | Kind | Column | Evidence | Suggested handling |
|---|---|---|---|---|
{{suspicion_table}}

Suspicions that data-profiler adds go after the table, numbered from A01.

## Items for the user to confirm

[TO FILL] List the handling choices the user must decide, one sentence each.
