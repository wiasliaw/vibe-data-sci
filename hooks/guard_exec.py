#!/usr/bin/env python3
"""PreToolUse hook: shell commands may only be read-only commands or plugin scripts (DECISIONS 143).

Agent code runs only through the executor scripts/run.py, inside the OS sandbox
(DECISIONS 136). This hook keeps Bash from running it any other way. Every
segment of a command (split on ; && || | & and newlines) must be one of:

  - a read-only command from READ_ONLY;
  - <python> <plugin script> [args]: <python> is named python, python3 or
    python3.N and resolves to a real executable (Mach-O on macOS, ELF on Linux,
    the latter NOT verified on real hardware), because a text file without a
    shebang would run as a shell script; the script lies in the plugin's
    scripts/ or skills/*/scripts/; the executor-only scripts (run.EXECUTOR_ONLY)
    run only as arguments of run.py.

Blocked anywhere: command substitution, process substitution, here-documents,
redirects that write a file (except /dev/null and 2>&1), environment
assignments before a command (PYTHONPATH would make a plugin script import agent
modules outside the sandbox), and `$` in the command or script position except
${CLAUDE_PLUGIN_ROOT}, which this hook expands.

Not blocked: MCP tools that run commands; plugin scripts reading or writing the
paths the agent passes them (guard_holdout.py and guard_state.py check named paths).
Exit 0 allows, exit 2 blocks.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

PLUGIN_ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import run as executor  # noqa: E402
import state  # noqa: E402

SHELL_TOOLS = {"Bash", "Monitor", "PowerShell"}
READ_ONLY = {"cat", "head", "tail", "wc", "ls", "stat", "file", "diff", "cmp", "cd", "pwd", "echo", "printf", "cut",
             "column", "tr", "nl", "true", "false", "test", "[", "jq", "grep", "rg", "find",
             "du", "df", "basename", "dirname", "realpath", "readlink", "date", "sleep", "which", "ps", "pgrep",
             "shasum", "od", "comm", "paste"}
# Not listed: sed (GNU sed's `e` runs commands), xxd (`-r` writes arbitrary bytes, such as an executable),
# awk, xargs, env, git, less (they run other commands); sort (`-o` writes a file, `--compress-program` runs one),
# uniq (`uniq IN OUT` writes OUT), tree (`-o` writes a file) (DECISIONS 154).
FORBIDDEN_ARGS = {"find": {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls"},
                  "rg": {"--pre"}}
PYTHON_NAME = re.compile(r"python(3(\.\d+)?)?")
SUBSTITUTION = re.compile(r"\$\(|`|<\(|>\(|<<")
PLUGIN_VAR = re.compile(r"\$\{CLAUDE_PLUGIN_ROOT\}|\$CLAUDE_PLUGIN_ROOT\b")
SEPARATORS = {";", "&", "&&", "|", "||", "|&", ";;"}
MAGIC = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce", b"\x7fELF")


def block(msg: str) -> None:
    print(f"vibe-data-sci guard_exec: {msg}", file=sys.stderr)
    sys.exit(2)


def is_executable_binary(path: str | None) -> bool:
    if not path:
        return False
    try:
        with open(os.path.realpath(path), "rb") as f:
            return f.read(4) in MAGIC
    except OSError:
        return False


def resolve_interpreter(word: str, cwd: str) -> str | None:
    if "/" in word:
        return word if os.path.isabs(word) else os.path.join(cwd, word)
    return shutil.which(word)


def plugin_script(word: str, cwd: str) -> str | None:
    """Plugin-relative path of a plugin script, or None."""
    p = os.path.realpath(word if os.path.isabs(word) else os.path.join(cwd, word))
    root = os.path.realpath(PLUGIN_ROOT)
    if not p.startswith(root + os.sep) or not p.endswith(".py") or not os.path.isfile(p):
        return None
    rel = os.path.relpath(p, root)
    parts = rel.split(os.sep)
    if parts[0] == "scripts" and len(parts) == 2:
        return rel
    if parts[0] == "skills" and len(parts) >= 4 and parts[2] == "scripts":
        return rel
    return None


def check_segment(toks: list[str], cwd: str, has_cd: bool) -> None:
    if not toks:
        return
    word = toks[0]
    if "=" in word.split("/")[0] and not word.startswith("="):
        block(f"environment assignments before a command are not allowed ({word.split('=')[0]}=...)")
    if "$" in word or (len(toks) > 1 and "$" in toks[1] and PYTHON_NAME.fullmatch(os.path.basename(word))):
        block("variables in the command or script position are not allowed; write the path out")
    name = os.path.basename(word)
    if word == name and name in READ_ONLY:
        bad = FORBIDDEN_ARGS.get(name, set()) & {t.split("=")[0] for t in toks[1:]}
        if bad:
            block(f"'{name} {sorted(bad)[0]}' can run or change files; it is not a read-only command")
        return
    if PYTHON_NAME.fullmatch(name):
        if not is_executable_binary(resolve_interpreter(word, cwd)):
            block(f"{word} is not a Python executable")
        if len(toks) < 2 or toks[1].startswith("-"):
            block("Python runs only plugin scripts here (no -c, -m or flags); run your own code with scripts/run.py")
        if has_cd and not os.path.isabs(toks[1]):
            block("after cd, give the plugin script as an absolute path")
        rel = plugin_script(toks[1], cwd)
        if rel is None:
            block(f"{toks[1]} is not a plugin script. Agent code runs only through the executor: "
                  "<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> <file> [args] (DECISIONS 136)")
        if rel in executor.EXECUTOR_ONLY:
            block(f"{rel} runs only through the executor: <py> ${{CLAUDE_PLUGIN_ROOT}}/scripts/run.py --flow <flow> "
                  f"${{CLAUDE_PLUGIN_ROOT}}/{rel} [args] (DECISIONS 141)")
        return
    block(f"'{name}' is not allowed in the shell here: only read-only commands and plugin scripts run. "
          "Write files with the Write or Edit tool; run code with <py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> <file>")


def segments(text: str) -> list[list[str]]:
    """Split a command into argv lists on shell operators; refuse writes, subshells and unparsable input."""
    out = []
    for line in text.split("\n"):
        lex = shlex.shlex(line, posix=False, punctuation_chars=";&|<>()")
        lex.whitespace_split = True
        try:
            raw = list(lex)
        except ValueError:
            block("the command cannot be parsed; write files with the Write tool and run code with scripts/run.py")
        cur: list[str] = []
        i = 0
        while i < len(raw):
            tok = raw[i]
            if tok in SEPARATORS:
                out.append(cur)
                cur = []
            elif tok and set(tok) <= set("()"):
                block("subshells are not allowed")
            elif tok and set(tok) <= set("<>&|"):
                target = raw[i + 1] if i + 1 < len(raw) else ""
                if cur and cur[-1] in ("0", "1", "2"):
                    cur.pop()
                if tok == "<":
                    pass
                elif not (target == "/dev/null" and tok in (">", ">>", "&>")) and not (tok == ">&" and target in ("1", "2")):
                    block("redirects that write files are not allowed; write files with the Write tool")
                i += 1
            else:
                cur.append(tok)
            i += 1
        out.append(cur)
    argvs = []
    for seg in out:
        try:
            argvs.append(shlex.split(" ".join(seg)))
        except ValueError:
            block("the command cannot be parsed")
    return argvs


def check_command(cmd: str, cwd: str) -> None:
    text = PLUGIN_VAR.sub(str(PLUGIN_ROOT).replace("\\", "\\\\"), cmd)
    if SUBSTITUTION.search(text):
        block("command substitution, process substitution and here-documents are not allowed")
    argvs = segments(text)
    has_cd = any(a and a[0] == "cd" for a in argvs)
    for argv in argvs:
        if argv and argv[0] in ("{", "}"):
            block("command groups are not allowed")
        check_segment(argv, cwd, has_cd)


def decide(hook: dict, project: Path) -> None:
    if hook.get("tool_name") in SHELL_TOOLS:
        check_command(str((hook.get("tool_input") or {}).get("command", "")), hook.get("cwd") or str(project))


def main() -> None:
    try:
        hook = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(0)
    project = state.hook_project(hook)
    if project is None:
        sys.exit(0)  # not a vibe-data-sci project
    try:
        decide(hook, project)
    except SystemExit:
        raise
    except Exception as e:  # fail closed inside a project
        block(f"internal error, blocking to stay safe: {type(e).__name__}: {e}")
    sys.exit(0)


if __name__ == "__main__":
    main()
