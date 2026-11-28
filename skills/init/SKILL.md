---
name: init
description: Set up a vibe-data-sci analysis project in the current folder. Detects the hardware and the GPU backend of PyTorch and TensorFlow, creates the project folders, writes project_profile.md and the project settings. Use when the user runs /vibe-data-sci:init, or asks for data analysis or modeling in a folder that has no project_profile.md. Run it again after the hardware, the Python environment or the plugin version changes.
---

# Initialize the project

Create a vibe-data-sci project in the user's analysis folder (the current working directory). Do every step with the scripts; do not create folders or edit settings files by hand, because a guard hook protects `.claude/settings.json` and blocks manual edits.

## Language

Write messages to the user, and the prose you add to reports and notebooks, in the language the
user writes in. Keep fixed strings in English exactly as written in this plugin: report headings,
`Verdict:` lines, `[TO FILL]` markers, and log line formats. `check_stage.py` and the hooks match
them literally, so a translated heading fails the stage check. When you hand work to a subagent,
name the user's language in the brief.

## Steps

1. **Find the project interpreter**. Run:

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/probe_env.py" --find-python --project .
   ```

   When the project already has `project_profile.md`, the first candidate in the list is the interpreter recorded there; keep it unless the user asks for a change. Reason: a different interpreter makes the earlier snapshots, models and notebooks run in a different environment. Otherwise, pick the one with the highest score. When the score is 0, or pandas or scikit-learn is missing, stop and tell the user: recommend creating an environment with `uv venv --python 3.12 .venv` and installing `pandas pyarrow scikit-learn statsmodels openpyxl jupytext nbclient ipykernel`, plus `torch` or `"tensorflow>=2.18,<2.20" tensorflow-metal` when neural networks are needed. Reason: TensorFlow 2.21 on Apple Silicon fails to import once `tensorflow-metal` is installed. Do not install packages yourself.

2. **Detect and write `project_profile.md`**:

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/probe_env.py" --python <absolute path of the project interpreter> --project . --write
   ```

   It imports PyTorch and TensorFlow in a separate subprocess; when an import fails, it records the reason and does not stop. CUDA detection is implemented but not verified on real hardware; say so plainly in the report.

3. **Create the folders and the project settings**:

   ```sh
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/scaffold.py" --project .
   ```

   It creates `data/raw`, `data/interim`, `data/holdout`, `notebooks`, `src`, `experiments`, `checkpoints`, `reports` and `logs`, plus the state file and the two log files, and writes `sandbox.enabled: false` and the permission rules for the plugin scripts to `.claude/settings.json`. Running it again does not overwrite existing files.

4. **Data sources**. When the user's message already names a data source, note it and pass it to the data-access skill; when it does not, explain that a file path or connection details can come later. The database account must be read-only; the data-access skill checks this when it fetches the data.

5. **Report**: in a one-page summary, state the detected GPU and memory, the backend of each of the two frameworks, the project interpreter, the data memory budget, which folders were created, and what the guards do and do not do:

   - The Claude Code sandbox is off (DECISIONS 106), because its configuration hides the GPU from subprocesses. Instead, the executor `scripts/run.py` runs the code that the agent writes in its own sandbox, and that sandbox can use the GPU (DECISIONS 136).
   - Hooks block direct access by tools and commands to `data/holdout/`, the state file, the two log files and `.claude/settings*.json`.
   - The test set can be evaluated only once, through `evaluate_holdout.py`.
   - Not blocked: the paths that a script reads inside its code; the hooks cannot see them. Do not say that these mechanisms cannot be bypassed.

## Notes

- After a plugin update, the install path changes, the `permissions.allow` rules stop working, and the plugin scripts start to ask for permission. Run this skill again then.
