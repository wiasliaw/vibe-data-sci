#!/usr/bin/env python3
"""Split a snapshot into a development set and a sealed test set (stage 4).

Methods: random, stratified (by the target), group (no group value spans both
sets). Time-ordered splits are split_time.py. A flow that came from an entry B
exploration does not split: --from-parent uses the parent's confirmation set
as the test set (SPEC 6, DECISIONS 35).

Writes:
  data/holdout/<flow>/test.parquet      sealed test set (0444); only evaluate_holdout.py reads it
  data/holdout/<flow>/split.json        sealed copy of the split record
  data/interim/<flow>/train.parquet     development set (0444); everything before stage 7 uses only this
  experiments/<flow>/split.json         public split record: method, seed, sizes, hashes, overlap checks

Refuses when: the flow is not in stage 4; a test set already exists for the
flow (the split happens once); the profile found duplicate rows and neither
--dedupe nor --keep-duplicates was given (duplicates across the split are a
leak, so the choice must be explicit).

Run unsandboxed through its excludedCommands entry, with the project interpreter.
Usage:
  split.py --flow ID --snapshot data/raw/NAME.parquet [--method random|stratified|group]
           [--group-col COL] [--test-frac 0.2] [--seed 0] [--dedupe | --keep-duplicates]
  split.py --flow ID --from-parent
Prints the public split record as JSON. Exit 1 with {"error": ...} on refusal.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import state  # noqa: E402

RO = stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH


class Refused(Exception):
    pass


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def write_ro(df, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    os.chmod(path, RO)
    return sha256(path)


def write_json_ro(obj: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        os.chmod(path, 0o644)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(path, RO)


def row_hashes(df) -> set[int]:
    import pandas as pd
    return set(pd.util.hash_pandas_object(df, index=False).tolist())


def flow_and_brief(project: Path, flow_id: str) -> tuple[dict, dict]:
    data = state.load_state(project)
    flow = state.get_flow(data, flow_id)
    if flow["stage"] != "4":
        raise Refused(f"flow {flow_id} is in stage {flow['stage']}; the split happens in stage 4")
    brief = state.read_brief(project)
    if not brief or not brief.get("target"):
        raise Refused("task_brief.md has no machine-readable target; finish stage 0 first")
    return flow, brief


def from_parent(project: Path, flow_id: str, flow: dict, brief: dict) -> dict:
    import pandas as pd
    parent = flow.get("parent")
    if not parent:
        raise Refused(f"flow {flow_id} has no parent; --from-parent is for flows picked in entry B")
    src = project / "data/holdout" / parent / "confirm.parquet"
    rec_p = project / "data/holdout" / parent / "exploration_split.json"
    if not src.exists() or not rec_p.exists():
        raise Refused(f"parent flow {parent} has no sealed confirmation set (data/holdout/{parent}/confirm.parquet)")
    prec = json.loads(rec_p.read_text())
    if sha256(src) != prec.get("confirm_sha256"):
        raise Refused("the parent's confirmation set changed after it was sealed")
    test = pd.read_parquet(src)
    dev_parts = [pd.read_parquet(project / "data/interim" / parent / f"{n}.parquet") for n in ("scan", "replicate")]
    train = pd.concat(dev_parts, ignore_index=True)
    return finish(project, flow_id, brief, train, test, {
        "method": "parent_confirmation_set", "parent": parent, "seed": prec.get("seed"),
        "source": prec.get("source"), "test_from": f"data/holdout/{parent}/confirm.parquet",
        "train_from": [f"data/interim/{parent}/scan.parquet", f"data/interim/{parent}/replicate.parquet"],
        "dedupe": prec.get("dedupe"), "group": prec.get("group"),
    })


def finish(project: Path, flow_id: str, brief: dict, train, test, meta: dict) -> dict:
    hold = project / "data/holdout" / flow_id
    if (hold / "test.parquet").exists():
        raise Refused(f"flow {flow_id} already has a sealed test set; the split happens once")
    target = brief["target"]
    overlap = len(row_hashes(train.drop(columns=[target], errors="ignore")) & row_hashes(test.drop(columns=[target], errors="ignore")))
    group = meta.get("group")
    group_overlap = None
    if group:
        group_overlap = len(set(train[group].dropna()) & set(test[group].dropna()))
    rec = {
        "flow": flow_id, **meta, "target": target,
        "rows_train": int(len(train)), "rows_test": int(len(test)),
        "feature_rows_in_both": int(overlap), "group_values_in_both": group_overlap,
        "created_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "test_file": f"data/holdout/{flow_id}/test.parquet", "train_file": f"data/interim/{flow_id}/train.parquet",
    }
    if brief.get("task_type") in ("binary", "multiclass") and target in train:
        rec["class_shares_train"] = {str(k): round(float(v), 4) for k, v in train[target].value_counts(normalize=True).items()}
        rec["class_shares_test"] = {str(k): round(float(v), 4) for k, v in test[target].value_counts(normalize=True).items()}
    rec["test_sha256"] = write_ro(test, hold / "test.parquet")
    rec["train_sha256"] = write_ro(train, project / "data/interim" / flow_id / "train.parquet")
    write_json_ro(rec, hold / "split.json")
    public = dict(rec)
    write_json_ro(public, project / "experiments" / flow_id / "split.json")
    return public


def run(a) -> dict:
    import numpy as np
    import pandas as pd
    project = Path(a.project).resolve() if a.project else state.find_project()
    if project is None:
        raise Refused("no vibe-data-sci project here")
    flow, brief = flow_and_brief(project, a.flow)
    if a.from_parent:
        return from_parent(project, a.flow, flow, brief)
    if not a.snapshot:
        raise Refused("--snapshot is required (or --from-parent)")
    snap = (project / a.snapshot).resolve() if not Path(a.snapshot).is_absolute() else Path(a.snapshot)
    raw = (project / "data/raw").resolve()
    if raw not in snap.parents:
        raise Refused("--snapshot must be a file in data/raw/ made by snapshot.py")
    rec_p = snap.with_name(snap.stem + ".source.json")
    if not rec_p.exists() or json.loads(rec_p.read_text()).get("sha256") != sha256(snap):
        raise Refused(f"{snap.name} has no matching source record; snapshots come from snapshot.py and are never modified")
    df = pd.read_parquet(snap)
    target = brief["target"]
    if target not in df.columns:
        raise Refused(f"target {target!r} from task_brief.md is not a column of {snap.name}")
    dups = int(df.duplicated().sum())
    if dups and not (a.dedupe or a.keep_duplicates):
        raise Refused(f"{dups} exact duplicate rows. Copies on both sides of the split leak the test set. "
                      "Pass --dedupe to drop them before splitting, or --keep-duplicates with a reason in task_brief.md")
    rows_source = len(df)
    if a.dedupe:
        df = df.drop_duplicates().reset_index(drop=True)
    method = a.method or ("stratified" if brief.get("task_type") in ("binary", "multiclass") else "random")
    rng = np.random.default_rng(a.seed)
    n = len(df)
    if method == "group":
        col = a.group_col or brief.get("group_column")
        if not col or col not in df.columns:
            raise Refused("--method group needs --group-col (or group_column in task_brief.md) naming a column")
        groups = df[col].astype("string").fillna("<NA>").unique()
        rng.shuffle(groups)
        sizes = df[col].astype("string").fillna("<NA>").value_counts()
        test_groups, count = set(), 0
        for g in groups:
            if count >= a.test_frac * n:
                break
            test_groups.add(g)
            count += int(sizes[g])
        is_test = df[col].astype("string").fillna("<NA>").isin(test_groups).to_numpy()
        meta_group = col
    elif method == "stratified":
        is_test = np.zeros(n, dtype=bool)
        for _, idx in df.groupby(target, dropna=False).indices.items():
            idx = np.array(idx)
            k = int(round(len(idx) * a.test_frac))
            is_test[rng.choice(idx, k, replace=False)] = True
        meta_group = None
    elif method == "random":
        is_test = np.zeros(n, dtype=bool)
        is_test[rng.choice(n, int(round(n * a.test_frac)), replace=False)] = True
        meta_group = None
    else:
        raise Refused(f"unknown method {method}; time-ordered splits use split_time.py")
    train, test = df[~is_test].reset_index(drop=True), df[is_test].reset_index(drop=True)
    return finish(project, a.flow, brief, train, test, {
        "method": method, "seed": a.seed, "test_frac": a.test_frac, "group": meta_group,
        "dedupe": bool(a.dedupe), "duplicates_in_source": dups, "rows_source": rows_source,
        "source": {"file": str(snap.relative_to(project)), "sha256": sha256(snap)},
    })


def main() -> int:
    ap = argparse.ArgumentParser(description="Split a snapshot into a development set and a sealed test set (stage 4).")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--snapshot", help="data/raw/<name>.parquet")
    ap.add_argument("--method", choices=["random", "stratified", "group"], help="default: stratified for classification, else random")
    ap.add_argument("--group-col")
    ap.add_argument("--test-frac", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=0)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dedupe", action="store_true", help="drop exact duplicate rows before splitting")
    g.add_argument("--keep-duplicates", action="store_true", help="keep duplicates on purpose (state why in task_brief.md)")
    ap.add_argument("--from-parent", action="store_true", help="use the parent exploration flow's confirmation set as the test set")
    ap.add_argument("--project")
    a = ap.parse_args()
    try:
        if not (0 < a.test_frac < 1):
            raise Refused("--test-frac must be between 0 and 1")
        out = run(a)
    except (Refused, state.StateError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
