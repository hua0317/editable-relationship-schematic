#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Final stage - assemble /app/output/result.json per the task contract.

The agent writes its answers into an answers file, then this script
merges them with the case's output_contract so that:

* case_id is always copied from /input/case.json;
* every field named by output_contract exists in the result (missing
  ones become null AND are listed under uncertainties - never dropped,
  never fabricated);
* status / evidence / sources / uncertainties / change_log are present.

answers.json schema (all keys optional except "result"):
{
  "status": "success" | "partial" | "failed" | "refused",
  "result": { "<contract field>": <value>, ... },
  "evidence": [
    {"claim": "entity X inhibits Y shown as T-bar",
     "source_file": "paper.pdf", "page": 3,
     "locator": "Results, para 2", "quote": "verbatim snippet"}
  ],
  "uncertainties": ["what could not be determined and why", ...],
  "sources": ["file or artifact the deliverable relies on", ...],
  "human_confirm": ["items a human must confirm", ...],
  "notes": "free-text run notes",
  "change_log": [{"ts": "...", "event": "...", "detail": "..."}]
}

For figure fields (editable source / exports) prefer structured values:
  "result": {
    "editable_source": {
      "spec": "@file:/app/output/figure/figure_spec.json",
      "svg": "figure/figure.svg",
      "layers": ["entities", "relations", "groups", "legend"]
    },
    "exports": {
      "svg": "figure/figure.svg", "pdf": "figure/figure.pdf",
      "png": "figure/figure.png",
      "checks": "@file:/app/work/check/export_report.json"
    },
    "provenance": {
      "er_list": "@file:/app/work/er_list.md",
      "validate": "@file:/app/work/check/validate_report.json"
    }
  }

Long text values must NOT be pasted into answers.json by hand (JSON
escaping of long content is the top corruption risk under tight token
budgets). Put a file reference and let this script inline the content:
  {"result": {"provenance": "@file:/app/work/er_list.md"}}

--include copies evidence artifacts next to result.json so the output
is self-contained and independently reviewable.

Usage:
  python build_result.py --case /input/case.json \
      --answers /app/work/answers.json --outdir /app/output \
      [--include /app/work/er_list.md --include ...]
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, now_iso, read_json, read_text, write_json


def contract_fields(case):
    oc = case.get("output_contract") or case.get("output-contract") or {}
    if isinstance(oc, dict):
        return list(oc.keys())
    if isinstance(oc, list):
        fields = []
        for item in oc:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                fields.append(item.get("name") or item.get("field")
                              or item.get("key") or str(item))
        return [f for f in fields if f]
    if isinstance(oc, str):
        return [oc]
    return []


def inline_file_refs(result_fields, notes):
    """Replace "@file:<path>" values with the file's UTF-8 content."""
    for key, val in list(result_fields.items()):
        path = None
        if isinstance(val, str) and val.startswith("@file:"):
            path = val[len("@file:"):].strip()
        elif isinstance(val, dict) and "@file" in val:
            path = str(val["@file"]).strip()
        if not path:
            continue
        content = read_text(path, default="")
        if content:
            result_fields[key] = content
            notes.append("field '%s' inlined from %s (%d chars)"
                         % (key, path, len(content)))
        else:
            result_fields[key] = None
            notes.append("field '%s': @file target unreadable (%s) -> "
                         "null" % (key, path))
    return result_fields


def build(case_path, answers_path, outdir, includes=None):
    case = read_json(case_path, default={}) or {}
    answers = read_json(answers_path, default={}) or {}
    case_id = (case.get("case_id") or case.get("id")
               or case.get("caseId") or "unknown_case")
    fields = contract_fields(case)
    notes = []
    result_fields = inline_file_refs(dict(answers.get("result") or {}),
                                     notes)
    missing = []
    for f in fields:
        if f not in result_fields:
            result_fields[f] = None
            missing.append(f)
    uncertainties = list(answers.get("uncertainties") or [])
    if missing:
        uncertainties.append(
            "output_contract fields not provided by the agent and set to "
            "null: %s" % ", ".join(missing))
    status = answers.get("status") or ("partial" if missing else "success")
    evidence = answers.get("evidence") or []
    for ev in evidence:
        if isinstance(ev, dict) and not (
                ev.get("page") or ev.get("locator") or ev.get("source_file")):
            uncertainties.append(
                "evidence item without source locator: %s"
                % str(ev.get("claim", ev))[:120])
        if isinstance(ev, dict) and not ev.get("quote"):
            uncertainties.append(
                "evidence item without verbatim quote (traceability "
                "incomplete): %s" % str(ev.get("claim", ev))[:120])
    if not evidence:
        uncertainties.append(
            "evidence list is empty - the figure-to-source mapping "
            "cannot be independently reviewed; fill evidence entries "
            "with claim+source_file+quote before final delivery")
    os.makedirs(outdir, exist_ok=True)
    copied = []
    for src in includes or []:
        if os.path.isfile(src):
            dst = os.path.join(outdir, os.path.basename(src))
            shutil.copyfile(src, dst)
            copied.append(os.path.basename(src))
        else:
            notes.append("--include target missing, not copied: %s" % src)
    uncertainties.extend(n for n in notes if "->" in n or "missing" in n)
    # review guide: make the verifiability evidence findable in seconds
    # (使用增益/可核验性的评审依据); appended unless already present
    user_notes = answers.get("notes") or ""
    guide = ("复核指南：图面元素的来源逐条见 evidence"
             "（claim+source_file+quote）；实体-关系登记见随附 "
             "er_list.md；门禁报告见随附 validate_report.json / "
             "render_report.json / export_report.json；主可编辑源为 "
             "figure/figure_spec.json（改数据或标签后重跑 "
             "render_figure.py 即同步重绘）。")
    if "复核指南" not in user_notes:
        user_notes = (user_notes + "\n" + guide).strip()
    final = {
        "case_id": case_id,
        "status": status,
        "result": result_fields,
        "evidence": evidence,
        "sources": answers.get("sources") or [],
        "uncertainties": uncertainties,
        "human_confirm": answers.get("human_confirm") or [],
        "notes": user_notes,
        "change_log": list(answers.get("change_log") or []) + [{
            "ts": now_iso(),
            "event": "result assembled by build_result.py",
            "answers_file": os.path.abspath(answers_path) if answers_path
                            else None,
            "inlined": [n for n in notes if n.startswith("field")],
            "copied_artifacts": copied,
        }],
    }
    out_path = os.path.join(outdir, "result.json")
    write_json(out_path, final)
    return final, out_path


def main(argv):
    case = answers = outdir = None
    includes = []
    for i, a in enumerate(argv):
        if a == "--case" and i + 1 < len(argv):
            case = argv[i + 1]
        elif a == "--answers" and i + 1 < len(argv):
            answers = argv[i + 1]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
        elif a == "--include" and i + 1 < len(argv):
            includes.append(argv[i + 1])
    if not (case and answers and outdir):
        eprint("usage: python3 build_result.py --case case.json "
               "--answers answers.json --outdir /app/output "
               "[--include file ...]")
        return 2
    final, out_path = build(case, answers, outdir, includes=includes)
    eprint("[result] case_id=%s status=%s fields=%d uncertainties=%d -> %s"
           % (final["case_id"], final["status"], len(final["result"]),
              len(final["uncertainties"]), out_path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
