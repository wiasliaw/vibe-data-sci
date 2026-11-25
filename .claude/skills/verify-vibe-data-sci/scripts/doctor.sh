#!/bin/sh
# Read-only check: is this checkout worth driving? Prints one line per check, exits 1 on the first failure.
REPO=$(cd "$(dirname "$0")/../../../.." && pwd)
fail() { echo "FAIL $1"; exit 1; }
command -v claude >/dev/null || fail "claude not on PATH"
echo "ok   claude $(claude --version 2>/dev/null | head -1)"
command -v python3 >/dev/null || fail "python3 not on PATH (hooks run on it)"
echo "ok   hook python3 $(python3 --version 2>&1)"
[ -f "$REPO/.claude-plugin/plugin.json" ] || fail "no .claude-plugin/plugin.json under $REPO"
out=$(cd "$REPO" && claude plugin validate . 2>&1)
echo "$out" | grep -q "Validation passed" || { echo "$out" | tail -20; fail "claude plugin validate"; }
echo "$out" | grep -qi "hook.*warn" && fail "claude plugin validate reports a hook warning"
echo "ok   claude plugin validate passed, hooks: $(echo "$out" | grep -c '❯ hooks:')"
for f in hooks/guard_holdout.py hooks/guard_sql.py hooks/guard_state.py hooks/log_prompt.py scripts/state.py scripts/check_stage.py; do
  python3 -m py_compile "$REPO/$f" 2>/dev/null || fail "$f does not compile on python3"
done
echo "ok   hook and state scripts compile on python3"
