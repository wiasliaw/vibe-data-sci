#!/usr/bin/env python3
"""Profile image or text data listed in a manifest snapshot (stage 2, image and text routes).

Images: size and color mode distribution, unreadable files, class shares,
rows per group, and exact duplicates by content hash, split into duplicates
inside one group and duplicates across groups (the second kind leaks through a
group split).
Text: length distribution in characters and words, empty texts, class shares,
rows per group, exact duplicate texts inside and across groups.

Writes reports/profile_<name>_media.json and .md with a suspicion list (ids M01...),
the same convention as profile.py, so the data-profiler agent can merge it.

Usage: profile_media.py --input data/raw/NAME.parquet --kind image|text [--path-col path]
                        [--root DIR] [--text-col text] [--label-col label] [--group-col COL]
                        [--max-images 3000] [--project DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path


def dup_report(keys, groups):
    by_key = {}
    for k, g in zip(keys, groups):
        by_key.setdefault(k, set()).add(g)
    counts = Counter(keys)
    dup_rows = sum(c - 1 for c in counts.values() if c > 1)
    cross = sum(1 for k, gs in by_key.items() if counts[k] > 1 and len(gs) > 1)
    return {"duplicate_rows": int(dup_rows), "duplicate_keys_across_groups": int(cross)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Profile image or text data from a manifest snapshot.")
    ap.add_argument("--input", required=True)
    ap.add_argument("--kind", required=True, choices=["image", "text"])
    ap.add_argument("--path-col", default="path")
    ap.add_argument("--root", help="folder that relative image paths start from")
    ap.add_argument("--text-col", default="text")
    ap.add_argument("--label-col", default="label")
    ap.add_argument("--group-col")
    ap.add_argument("--max-images", type=int, default=3000)
    ap.add_argument("--name")
    ap.add_argument("--project", default=".")
    a = ap.parse_args()
    import numpy as np
    import pandas as pd
    df = pd.read_parquet(a.input) if a.input.endswith(".parquet") else pd.read_csv(a.input)
    name = a.name or Path(a.input).stem
    groups = df[a.group_col].astype(str).tolist() if a.group_col and a.group_col in df.columns else ["_all"] * len(df)
    sus = []

    def flag(kind, evidence, suggestion):
        sus.append({"id": f"M{len(sus) + 1:02d}", "kind": kind, "evidence": evidence, "suggestion": suggestion})

    out = {"name": name, "kind": a.kind, "rows": len(df)}
    if a.label_col in df.columns:
        shares = df[a.label_col].astype(str).value_counts(normalize=True)
        out["class_shares"] = {k: round(float(v), 4) for k, v in shares.items()}
        if len(shares) > 1 and shares.min() < 0.2:
            flag("class_imbalance", f"smallest class is {shares.min():.1%}", "stratify the split and avoid accuracy as the only metric")
    if a.group_col and a.group_col in df.columns:
        gc = df[a.group_col].astype(str).value_counts()
        out["groups"] = {"count": int(len(gc)), "rows_min": int(gc.min()), "rows_max": int(gc.max())}
    if a.kind == "image":
        sizes, modes, bad, keys = Counter(), Counter(), [], []
        sample = df.head(a.max_images)
        from PIL import Image
        for p in sample[a.path_col]:
            fp = Path(p) if Path(p).is_absolute() or not a.root else Path(a.root) / p
            try:
                data = fp.read_bytes()
                keys.append(hashlib.md5(data).hexdigest())
                with Image.open(fp) as im:
                    sizes[f"{im.size[0]}x{im.size[1]}"] += 1
                    modes[im.mode] += 1
            except Exception as e:  # noqa: BLE001
                bad.append(f"{p}: {type(e).__name__}")
                keys.append(f"bad:{p}")
        out.update({"profiled_images": len(sample), "sizes": dict(sizes.most_common(10)), "modes": dict(modes), "unreadable": bad[:20],
                    **dup_report(keys, groups[:len(keys)])})
        if bad:
            flag("unreadable", f"{len(bad)} files cannot be opened, e.g. {bad[0]}", "drop or replace them; record which in the cleaning log")
        if len(sizes) > 1:
            flag("mixed_sizes", f"{len(sizes)} different sizes: {dict(sizes.most_common(3))}", "resize in the data loader (image_size in the fine-tuning config)")
    else:
        t = df[a.text_col].fillna("").astype(str)
        chars, words = t.str.len().to_numpy(), t.str.split().str.len().fillna(0).to_numpy()
        pct = lambda v: {f"p{q}": float(np.percentile(v, q)) for q in (50, 90, 95, 99)} | {"max": int(v.max(initial=0))}
        out.update({"length_chars": pct(chars), "length_words": pct(words), "empty": int((chars == 0).sum()),
                    **dup_report(t.str.strip().str.lower().tolist(), groups)})
        flag("length_distribution", f"words per text p50 {out['length_words']['p50']:.0f}, p95 {out['length_words']['p95']:.0f}, max {out['length_words']['max']}",
             "choose max_length from this distribution and report the share of texts that get truncated")
        if out["empty"]:
            flag("empty_text", f"{out['empty']} empty texts", "drop them or keep them as a class signal; say which")
    if out.get("duplicate_rows"):
        flag("duplicates", f"{out['duplicate_rows']} duplicate items; {out['duplicate_keys_across_groups']} duplicated contents appear in more than one group",
             "duplicates across groups leak through a group split; remove them before stage 4")
    out["suspicions"] = sus
    rep = Path(a.project).resolve() / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    (rep / f"profile_{name}_media.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    lines = [f"# Media data profile: {name} ({a.kind})", "", f"{len(df)} rows.", "", "## Statistics", "", "```json", json.dumps({k: v for k, v in out.items() if k != "suspicions"}, ensure_ascii=False, indent=1), "```",
             "", "## Suspicions", "", "| ID | Kind | Evidence | Suggested handling |", "|---|---|---|---|"]
    lines += [f"| {s['id']} | {s['kind']} | {s['evidence']} | {s['suggestion']} |" for s in sus] or ["| - | - | the script found no suspicions | - |"]
    (rep / f"profile_{name}_media.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"report": f"reports/profile_{name}_media.md", "suspicions": [f"{s['id']} {s['kind']}" for s in sus]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
