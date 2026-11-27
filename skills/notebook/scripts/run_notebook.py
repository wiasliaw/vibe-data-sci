#!/usr/bin/env python3
"""Run a notebook in a fresh interpreter, top to bottom, and report the first failing cell.

Notebooks are edited as jupytext percent-format .py files (SPEC 8). Given a
.py file, this converts it to the paired .ipynb (overwriting the .ipynb) and
executes every code cell in order, in a new child process, so no state survives
from earlier work.

Execution uses IPython's InteractiveShell inside that child process, not a
Jupyter kernel. Reason: the Claude Code sandbox, when it is on, forbids binding
local TCP ports and Unix sockets, which a Jupyter kernel needs (DECISIONS 89, 108).
IPython still gives magics, display() and rich output. Matplotlib figures are
rendered with the Agg backend and stored as PNG outputs.

Refuses a notebook whose source mentions `holdout`: delivery notebooks never
read the test set; they read reports/<flow>/test_metrics.json instead.

Writes the executed .ipynb with outputs next to the source, and notebook.json in
the run dir: ok, cell count, the failing cell (index, first lines, error name and
message), and the sha256 of the .py and .ipynb. The executor records both, so
check_stage.py can tell whether the delivered files are the ones that ran.

Runs only through the executor (DECISIONS 141), which runs a file under
notebooks/ with this script inside its sandbox:
  <py> scripts/run.py --flow ID notebooks/NAME.py [--timeout 3600]
Prints the record as JSON; exit 1 when a cell fails.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def sha(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def child(nb_in: str, nb_out: str, project: str) -> int:
    """Execute every code cell of nb_in in this process and write nb_out with outputs."""
    import base64
    import io
    import traceback
    os.environ.setdefault("MPLBACKEND", "Agg")
    import nbformat
    from IPython.core.interactiveshell import InteractiveShell
    from IPython.utils.capture import capture_output
    os.chdir(project)
    sys.path.insert(0, project)
    nb = nbformat.read(nb_in, as_version=4)
    shell = InteractiveShell.instance()
    count = 0
    failed = None
    for i, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        count += 1
        cell.execution_count = count
        outputs = []
        with capture_output() as cap:
            res = shell.run_cell(cell.source, store_history=True)
        if cap.stdout:
            outputs.append(nbformat.v4.new_output("stream", name="stdout", text=cap.stdout))
        if cap.stderr:
            outputs.append(nbformat.v4.new_output("stream", name="stderr", text=cap.stderr))
        for o in cap.outputs:
            outputs.append(nbformat.v4.new_output("display_data", data=o.data, metadata=o.metadata or {}))
        try:
            import matplotlib.pyplot as plt
            for num in plt.get_fignums():
                buf = io.BytesIO()
                plt.figure(num).savefig(buf, format="png", bbox_inches="tight")
                outputs.append(nbformat.v4.new_output("display_data", data={"image/png": base64.b64encode(buf.getvalue()).decode()}))
            plt.close("all")
        except ImportError:
            pass
        err = res.error_in_exec or res.error_before_exec
        if err is None and res.result is not None:
            data, md = shell.display_formatter.format(res.result)
            outputs.append(nbformat.v4.new_output("execute_result", data=data, metadata=md, execution_count=count))
        if err is not None:
            tb = traceback.format_exception(type(err), err, err.__traceback__)
            outputs.append(nbformat.v4.new_output("error", ename=type(err).__name__, evalue=str(err), traceback=tb))
            cell.outputs = outputs
            failed = {"index": i, "first_lines": cell.source.splitlines()[:5], "ename": type(err).__name__, "evalue": str(err)[:500]}
            break
        cell.outputs = outputs
    nbformat.write(nb, nb_out)
    print(json.dumps({"cells": sum(1 for c in nb.cells if c.cell_type == "code"), "failed_cell": failed}))
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Execute a notebook in a fresh interpreter and report the first failing cell.")
    ap.add_argument("notebook", nargs="?")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds for the whole notebook")
    ap.add_argument("--project", default=".")
    ap.add_argument("--child", nargs=2, metavar=("IN", "OUT"), help=argparse.SUPPRESS)
    a = ap.parse_args()
    project = Path(a.project).resolve()
    if a.child:
        return child(a.child[0], a.child[1], str(project))
    run_dir = os.environ.get("VDS_RUN_DIR")
    if not run_dir:
        print(json.dumps({"ok": False, "error": "run notebooks through the executor: <py> scripts/run.py --flow <flow> notebooks/<name>.py (DECISIONS 141)"}))
        return 1
    import jupytext
    import nbformat
    src = Path(a.notebook)
    src = (src if src.is_absolute() else project / src).resolve()
    py_p, nb_p = src.with_suffix(".py"), src.with_suffix(".ipynb")
    text = (py_p if py_p.exists() else nb_p).read_text(encoding="utf-8")
    rec = {"notebook": str(nb_p.relative_to(project)), "source": str(py_p.relative_to(project)) if py_p.exists() else None,
           "ok": False, "at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "python": sys.executable,
           "engine": "IPython InteractiveShell in a fresh process"}
    if "holdout" in text.lower():
        rec["error"] = "the notebook mentions 'holdout'; delivery notebooks never read the test set"
    else:
        nb = jupytext.read(py_p) if py_p.exists() else nbformat.read(nb_p, as_version=4)
        for c in nb.cells:
            if c.cell_type == "code":
                c.outputs, c.execution_count = [], None
        with tempfile.TemporaryDirectory(prefix="vds-nb-") as tmp:
            env = dict(os.environ, IPYTHONDIR=str(Path(tmp) / "ipython"), MPLCONFIGDIR=str(Path(tmp) / "mpl"), MPLBACKEND="Agg")
            nb_in = Path(tmp) / "in.ipynb"
            nbformat.write(nb, nb_in)
            try:
                r = subprocess.run([sys.executable, __file__, "--project", str(project), "--child", str(nb_in), str(nb_p)],
                                   capture_output=True, text=True, timeout=a.timeout, env=env)
                last = (r.stdout.strip().splitlines() or ["{}"])[-1]
                info = json.loads(last) if last.startswith("{") else {}
                rec["cells"] = info.get("cells")
                if r.returncode == 0:
                    rec["ok"] = True
                elif info.get("failed_cell"):
                    f = info["failed_cell"]
                    rec["failed_cell"] = f
                    rec["error"] = f"cell {f['index']} raised {f['ename']}: {f['evalue'][:300]}"
                else:
                    rec["error"] = "the notebook runner crashed: " + " | ".join(r.stderr.strip().splitlines()[-6:])
            except subprocess.TimeoutExpired:
                rec["error"] = f"timed out after {a.timeout}s"
    rec["sha256_py"] = sha(py_p)
    rec["sha256_ipynb"] = sha(nb_p)
    out = Path(run_dir) / "notebook.json"
    out.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(rec, ensure_ascii=False, indent=1))
    return 0 if rec["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
