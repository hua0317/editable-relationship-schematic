#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Merge figure-spec fragments into figure_spec.json.

Why: under a per-response token budget, writing a large figure_spec.json
in ONE response is the top truncation/corruption point. Writing several
small fragments across responses is safe. This script merges them.

Fragment layout (any subset, all UTF-8 JSON):

  /app/work/spec_parts/base.json       object: figure / legend / chart /
                                       annotations / layout / case_id /
                                       spec_version / panels
  /app/work/spec_parts/entities.json   list of entity objects
  /app/work/spec_parts/relations.json  list of relation objects
  /app/work/spec_parts/groups.json     list of group objects
  /app/work/spec_parts/annotations.json list of annotation objects
  /app/work/spec_parts/panels.json     list of panel sub-specs
  /app/work/spec_parts/panel_<label>.json  one panel sub-spec per file
                                       (appended after panels.json)

Later fragments of the same key EXTEND the list; base.json keys are
overridden only when present. The merged spec is written to --out
(default /app/work/figure_spec.json). Run validate_spec.py afterwards.

Usage:
  python3 merge_spec.py --parts /app/work/spec_parts \
      --out /app/work/figure_spec.json
"""
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, read_json, write_json

LIST_KEYS = ("entities", "relations", "groups", "annotations", "panels")


def merge(parts_dir, out_path):
    if not os.path.isdir(parts_dir):
        eprint("[merge] parts dir not found: %s" % parts_dir)
        return 2
    spec = {"spec_version": "1.0"}
    base = read_json(os.path.join(parts_dir, "base.json"), default=None)
    if isinstance(base, dict):
        spec.update(base)
    elif base is not None:
        eprint("[merge] base.json is not a JSON object; ignored")
    counts = {}
    for key in LIST_KEYS:
        items = []
        frag = read_json(os.path.join(parts_dir, key + ".json"),
                         default=None)
        if isinstance(frag, list):
            items.extend(frag)
        elif frag is not None:
            eprint("[merge] %s.json is not a list; ignored" % key)
        if key == "panels":
            for p in sorted(glob.glob(os.path.join(parts_dir,
                                                   "panel_*.json"))):
                sub = read_json(p, default=None)
                if isinstance(sub, dict):
                    items.append(sub)
                else:
                    eprint("[merge] %s is not a panel object; ignored" % p)
        if items or key in spec:
            spec[key] = list(spec.get(key) or []) + items
        counts[key] = len(spec.get(key) or [])
    for key in LIST_KEYS:
        spec.setdefault(key, [])
    spec.setdefault("legend", {"categories": [],
                               "show_relation_glyphs": True})
    spec.setdefault("chart", None)
    spec.setdefault("layout", {})
    if not spec.get("figure"):
        eprint("[merge] WARNING: no figure{} in fragments; set type/"
               "preset in base.json before rendering")
    write_json(out_path, spec)
    eprint("[merge] %s <- %s (%s)" % (
        out_path, parts_dir,
        ", ".join("%s=%d" % (k, v) for k, v in counts.items() if v)))
    return 0


def main(argv):
    parts = out = None
    for i, a in enumerate(argv):
        if a == "--parts" and i + 1 < len(argv):
            parts = argv[i + 1]
        elif a == "--out" and i + 1 < len(argv):
            out = argv[i + 1]
    if not parts:
        eprint("usage: python3 merge_spec.py --parts /app/work/spec_parts "
               "--out /app/work/figure_spec.json")
        return 2
    return merge(parts, out or "/app/work/figure_spec.json")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
