---
name: data-exploration
description: Exploration mode (entry B) for a vibe-data-sci project - when the user has data but no specific question and wants to find unknown, decision-relevant patterns. Splits the data into scan, replication and confirmation sets, scans the scan set systematically, keeps only findings that replicate, filters known facts, and hands each finding the user picks to its own entry A flow that tests it on the sealed confirmation set. Use for "what patterns are in this data", "find something interesting", "explore this dataset".
---

# Exploration mode (entry B)

The output of exploration is **hypotheses**, not conclusions (DECISIONS 11). Only an entry A flow can produce a conclusion, on the confirmation set.

The flow: B1 scope definition (review point) → B2 exploration scan → B3 pick findings (review point) → one entry A flow for each picked finding. Review points follow the same rules as in the analysis-workflow skill: a one-page summary (what was done, what was found, what you need to decide), end the turn, and record the confirmation with the `prompt_id` of the user's reply.

`<py>` is the project interpreter from `project_profile.md`.

## Language

Write messages to the user, and the prose you add to reports and notebooks, in the language the
user writes in. Keep fixed strings in English exactly as written in this plugin: report headings,
`Verdict:` lines, `[TO FILL]` markers, and log line formats. `check_stage.py` and the hooks match
them literally, so a translated heading fails the stage check. When you hand work to a subagent,
name the user's language in the brief.

## B1 Scope definition

1. `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py new-flow --entry B`, and note the flow id (`b1`).
2. Copy `${CLAUDE_PLUGIN_ROOT}/templates/scope_brief.md` to `scope_brief.md` and fill it in from the user's words: the data, the outcome column the user cares about, the domain background, the decisions that can be affected, and the columns to leave out of the scan. Do not propose hypotheses for the user.
3. Copy `${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/reference/known_facts.md` to `known_facts.md` in the project root (keep it if it already exists), and write the known facts the user names into it.
4. Register both files (`state.py add-artifact`), give the review summary, wait for the confirmation, then `advance`.

## B2 Exploration scan

1. Data and profile: follow the data-access and data-profiling skills to produce the snapshot and the profile report, and register them in B2.
2. **Split into three sets before you look at relations in the data**:

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/scripts/scan.py split --flow <flow> --snapshot data/raw/<name>.parquet [--dedupe]
   ```

   Scan set 40%, replication set 30%, confirmation set 30% (split by group when the scope brief has `group_column`). The confirmation set is sealed in `data/holdout/<flow>/confirm.parquet`, and entry B must not read it at any point. Reason: the scan set and the replication set have both been looked at; if a test set is later split from the same data, the test set overlaps the data that produced the hypotheses, and the conclusion does not hold (DECISIONS 35).
3. Scan (read only the scan set): `<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/scripts/scan.py scan --flow <flow>`. It tests the correlations of numeric columns, the mean difference of each category, level shifts over time, and the interaction of each category with the high quantile of each numeric column, and controls the false discovery rate over all tests together (Benjamini-Hochberg, q < 0.05). Reason: when you scan many ways of slicing the data, a few slices always look significant.
4. Replicate (read only the replication set): `<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-exploration/scripts/replicate.py --flow <flow>`. A finding replicates only with the same direction, at least half the effect, and q < 0.05; the others stay only in `dropped` of `findings.json`, must not go on the list, and must not be added back on the grounds that they "may be real".
5. Fill in the `[TO FILL]` of each finding in `reports/<flow>/findings.md`: what decision this would change; whether it is only a known fact (check against `known_facts.md`) or an artifact of how the data was produced. Explain findings that duplicate each other (different slices of the same thing) together.
6. Hand the review to the `finding-reviewer` subagent. It writes `reports/<flow>/finding_review.md`; go on to B3 only when the verdict is `Verdict: pass`. Mark the findings it recommends dropping in the list and give the reasons.
7. Register `findings.md` and `finding_review.md`, then `advance`.

## B3 Pick findings

1. The review summary lists the findings that replicated (id, one sentence, effect size, confidence, decision value, review comments) and asks the user to pick and to give reasons.
2. After the user replies, record the confirmation. For each picked finding:
   - `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py new-flow --entry A --parent <B flow>`, and note the child flow id.
   - Write `task_brief_<child flow>.md` for the child flow (template `templates/task_brief.md`). The goal is to test this finding on the confirmation set, and the constraints section states "the test set is the parent flow's confirmation set".
   - `state.py note --flow <child flow> --text "<finding id> from <B flow>: <one sentence>"`.
3. Write the reasons for each pick and drop into the `## Pick and drop log` section of `known_facts.md`, in the format of the reference file: one line `- Picked F03: <…>. Reason: <…>. Created flow <…>.` per picked finding and one line `- Dropped F05: <…>. Reason: <…>. Similar findings count as known from now on.` per dropped finding. Reason: the next exploration can then filter out similar findings.
4. `advance` the B flow to `done`. After that, each child flow follows the analysis-workflow skill from stage 0; stages 1 and 2 can register the snapshot and profile report that the parent flow already has; **stage 4 always uses** `<py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/split.py --flow <child flow> --from-parent`, which takes the parent flow's confirmation set as the test set and does not re-split. Descriptive findings (correlations, differences between groups) take the `analysis` path: write `src/analyze.py`, and stage 7 recomputes the same estimate on the confirmation set (DECISIONS 134); there is no need to turn the finding into a modeling task to use the confirmation set. When the confirmation set is too small (for example fewer than 500 rows, or fewer than 50 rows in the subgroup of interest), stop and ask the user for new data.

## Reference files

- `reference/known_facts.md`: the format of the known facts and of the pick and drop log.
