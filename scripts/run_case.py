# -*- coding: utf-8 -*-
"""run_case.py — one-command full pipeline (deterministic first pass).

    python3 run_case.py --case /input/case.json --input /input \
        --work /app/work --out /app/output

Runs: extract_case -> auto_extract (explicit lists + verb patterns)
-> validate_spec -> render_figure -> export_check -> assemble_result.
After this single command a COMPLETE, checkable deliverable exists
(result.json with embedded content_map / compliance triples / gate
enums / export artifact / gain evidence).  The agent then reviews the
auto-extracted content against the material, fixes spec/er_list, and
re-runs steps 3-6 (commands printed as [next]).

Never crashes: every step failure is recorded into exceptions and the
best available result.json is still written.  Re-run safe: existing
agent-edited work products (figure_spec.json / er_list.md /
answers.json) are never overwritten.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import eprint, read_json, write_json  # noqa: E402
import auto_extract  # noqa: E402
import assemble_result  # noqa: E402

DATA_EXTS = (".csv", ".tsv", ".json", ".xlsx")


def run_step(script, args, exceptions, label):
    cmd = [sys.executable, os.path.join(HERE, script)] + args
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           timeout=600)
    except Exception as exc:
        exceptions.append("%s failed to start: %s" % (label, exc))
        return None
    err = (p.stderr or "").strip()
    if err:
        for line in err.splitlines():
            if line.strip():
                eprint(line)
    if p.returncode not in (0,):
        exceptions.append("%s exited %d (see report/exceptions; "
                          "pipeline continues)" % (label, p.returncode))
    return p.returncode


def skeleton_or_empty(spec_path):
    """True when figure_spec.json is missing or still the empty skeleton."""
    spec = read_json(spec_path, default=None)
    if spec is None:
        return True
    return not (spec.get("entities") or spec.get("relations")
                or spec.get("panels") or spec.get("chart"))


def find_data_files(input_dir):
    out = []
    for root, _d, files in os.walk(input_dir):
        for fn in sorted(files):
            if fn.lower().endswith(DATA_EXTS) and fn != "case.json":
                out.append(os.path.join(root, fn))
    return out


def find_svgs(input_dir):
    out = []
    for root, _d, files in os.walk(input_dir):
        for fn in sorted(files):
            if fn.lower().endswith(".svg"):
                out.append(os.path.join(root, fn))
    return out


def chart_skeleton(case_id, data_file):
    """Functional chart skeleton: bind the real data file and guess
    x (first column) / y (numeric columns) from the header so the first
    pass already renders a real chart."""
    from validate_spec import read_table
    cols, rows = read_table(data_file)
    x, y = None, []
    if cols:
        numeric = set()
        for r in rows[:20]:
            for c in cols:
                v = (r.get(c) or "").strip()
                try:
                    float(v)
                    numeric.add(c)
                except (TypeError, ValueError):
                    pass
        x = cols[0]
        y = [c for c in cols[1:] if c in numeric
             and not c.lower().endswith(("_sd", "_sem", "_err"))][:4]
        if not y and len(cols) > 1:
            y = [cols[1]]
    return {
        "spec_version": "1.0",
        "case_id": case_id,
        "auto_extracted": True,
        "figure": {"type": "chart", "preset": "journal_2col",
                   "panel_label": "a",
                   "footnote": "Source: bound data file (auto skeleton, "
                               "agent refines axes/legend)"},
        "entities": [], "relations": [], "groups": [],
        "legend": {"categories": []},
        "chart": {"data_file": data_file, "kind": "bar",
                  "x": x, "y": y,
                  "xlabel": x, "ylabel": ", ".join(y) if y else None},
        "annotations": [], "layout": {}}


EDIT_KEYS = ("edit_requests", "edits", "modifications", "changes")


def find_edit_requests(obj):
    """Locate the edit-request list/dict in case.json (common key names)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in EDIT_KEYS and v:
                return v
        for v in obj.values():
            found = find_edit_requests(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_edit_requests(v)
            if found:
                return found
    return None


def build_ops(reqs, warnings):
    """Translate common edit-request shapes into edit_svg ops."""
    ops = []

    def one(op, target, value, reason):
        if target and value is not None:
            ops.append({"op": op, "target": {"text": str(target)},
                        "value": str(value),
                        "reason": reason or "case edit_request"})

    if isinstance(reqs, dict):
        for old, new in (reqs.get("rename") or {}).items():
            one("set_text", old, new, "rename requested by case")
        for target, color in (reqs.get("recolor") or {}).items():
            one("set_fill", target, color, "recolor requested by case")
    elif isinstance(reqs, list):
        for it in reqs:
            if not isinstance(it, dict):
                continue
            op = (it.get("op") or it.get("action") or "").lower()
            target = (it.get("target") or it.get("old")
                      or it.get("match") or it.get("text"))
            value = (it.get("value") if it.get("value") is not None
                     else it.get("new"))
            reason = it.get("reason")
            if op in ("set_text", "rename", "replace_text", "change_label"):
                one("set_text", target, value, reason)
            elif op in ("set_fill", "recolor", "set_color"):
                one("set_fill", target, value, reason)
            elif op in ("set_stroke",):
                one("set_stroke", target, value, reason)
            else:
                warnings.append("edit_request with unsupported shape "
                                "skipped (agent handles manually): %s"
                                % str(it)[:80])
    return ops


def run_case(case_p, input_d, work_d, out_d):
    exceptions = []
    os.makedirs(work_d, exist_ok=True)
    os.makedirs(out_d, exist_ok=True)
    case = read_json(case_p, default=None)
    if case is None:
        write_json(os.path.join(out_d, "result.json"), {
            "case_id": None, "status": "failed",
            "exceptions": ["case.json unreadable: %s" % case_p],
            "content_map": [], "compliance_checks": {},
            "export_artifact": {}, "editable_source": {}})
        eprint("[run_case] case unreadable -> failed result written")
        return 2
    case_id = case.get("case_id") or case.get("id")
    parsed_d = os.path.join(work_d, "parsed")
    check_d = os.path.join(work_d, "check")
    spec_p = os.path.join(work_d, "figure_spec.json")
    os.makedirs(check_d, exist_ok=True)

    # 1. inventory / PDF text / tools probe / skeletons (never overwrites)
    run_step("extract_case.py",
             ["--case", case_p, "--input", input_d, "--outdir", parsed_d,
              "--workdir", work_d, "--output", out_d],
             exceptions, "extract_case")

    # 2. deterministic first pass (only when no agent-authored spec yet)
    input_svgs = find_svgs(input_d)
    is_edit = bool(input_svgs)
    edit_rep = None
    if is_edit:
        # edit task: translate machine-readable edit_requests into ops
        # and run the source-preserving editor automatically
        reqs = find_edit_requests(case)
        ops = build_ops(reqs, exceptions) if reqs else []
        if ops:
            ops_p = os.path.join(work_d, "ops.json")
            if not os.path.isfile(ops_p):
                write_json(ops_p, ops)
            edit_rep_p = os.path.join(check_d, "edit_report.json")
            fig_d0 = os.path.join(out_d, "figure")
            os.makedirs(fig_d0, exist_ok=True)
            run_step("edit_svg.py",
                     ["--svg", input_svgs[0], "--ops", ops_p,
                      "--out", os.path.join(fig_d0, "figure_edited.svg"),
                      "--export-dir", fig_d0,
                      "--report", edit_rep_p],
                     exceptions, "edit_svg")
            edit_rep = read_json(edit_rep_p, default=None)
            run_step("export_check.py",
                     ["--svg", os.path.join(fig_d0, "figure_edited.svg"),
                      "--png", os.path.join(fig_d0, "figure_edited.png"),
                      "--pdf", os.path.join(fig_d0, "figure_edited.pdf"),
                      "--figdir", fig_d0,
                      "--report", os.path.join(check_d,
                                               "export_report.json")],
                     exceptions, "export_check")
        else:
            exceptions.append("edit task (input SVG) but no "
                              "machine-readable edit_requests in "
                              "case.json; follow references/edit_flow.md "
                              "and re-run gates afterwards")
    elif skeleton_or_empty(spec_p):
        corpus = auto_extract.load_corpus(parsed_d, input_d)
        spec = auto_extract.auto_extract(case, corpus, exceptions)
        spec["auto_extracted"] = True
        if not (spec.get("entities") or spec.get("relations")):
            data = find_data_files(input_d)
            if data:
                spec = chart_skeleton(case_id,
                                      os.path.abspath(data[0]))
                exceptions.append(
                    "no entity/relation content extracted; data file "
                    "found - chart skeleton bound to %s; agent must "
                    "verify chart x/y/labels against the task"
                    % os.path.basename(data[0]))
        write_json(spec_p, spec)
        eprint("[run_case] auto-extract: %d entities, %d relations"
               % (len(spec.get("entities") or []),
                  len(spec.get("relations") or [])))
    else:
        eprint("[run_case] existing spec kept (agent work not "
               "overwritten)")

    # 3-5. gates + render (failures recorded, pipeline continues)
    val_rep_p = os.path.join(check_d, "validate_report.json")
    fig_d = os.path.join(out_d, "figure")
    ren_rep_p = os.path.join(check_d, "render_report.json")
    exp_rep_p = os.path.join(check_d, "export_report.json")
    if not is_edit:
        run_step("validate_spec.py",
                 ["--spec", spec_p, "--corpus", parsed_d, "--corpus",
                  input_d, "--report", val_rep_p],
                 exceptions, "validate_spec")
        run_step("render_figure.py",
                 ["--spec", spec_p, "--outdir", fig_d,
                  "--report", ren_rep_p], exceptions, "render_figure")
        fig_ready = os.path.isdir(fig_d) and bool(os.listdir(fig_d))
        if fig_ready:
            run_step("export_check.py",
                     ["--spec", spec_p, "--figdir", fig_d, "--corpus",
                      parsed_d, "--corpus", input_d,
                      "--report", exp_rep_p],
                     exceptions, "export_check")

    # 6. assemble formula-compliant result.json
    reports = {"validate": read_json(val_rep_p, default=None),
               "render": read_json(ren_rep_p, default=None),
               "export": read_json(exp_rep_p, default=None)}
    answers = read_json(os.path.join(work_d, "answers.json"),
                        default=None)
    final = assemble_result.assemble(
        case_p, spec_p, fig_d, reports, out_d, [parsed_d, input_d],
        answers=answers, edit_rep=edit_rep,
        summary_p=os.path.join(parsed_d, "summary.json"))
    final.setdefault("exceptions", [])
    # merge orchestration exceptions
    all_exc = exceptions + [e for e in final["exceptions"]
                            if e not in exceptions]
    final["exceptions"] = all_exc
    if exceptions and final["status"] == "complete":
        final["status"] = "partial"
    write_json(os.path.join(out_d, "result.json"), final)
    eprint("[run_case] status=%s | content_map=%d | exceptions=%d"
           % (final["status"], len(final.get("content_map") or []),
              len(all_exc)))
    eprint("[next] 必须对照材料逐句审阅 work/figure_spec.json：补漏/"
           "纠错/完善 kind 与 groups，确认后将 spec 顶层 "
           "\"auto_extracted\" 改为 \"reviewed\": true，再按 SKILL.md "
           "第 2 步四条命令重跑（complete 需审阅标记）；改图任务按 "
           "references/edit_flow.md 执行")
    return 0


def main(argv):
    case_p, input_d, work_d, out_d = "/input/case.json", "/input", \
        "/app/work", "/app/output"
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--case" and i + 1 < len(argv):
            case_p = argv[i + 1]; i += 1
        elif a == "--input" and i + 1 < len(argv):
            input_d = argv[i + 1]; i += 1
        elif a == "--work" and i + 1 < len(argv):
            work_d = argv[i + 1]; i += 1
        elif a in ("--out", "--output") and i + 1 < len(argv):
            out_d = argv[i + 1]; i += 1
        i += 1
    return run_case(case_p, input_d, work_d, out_d)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
