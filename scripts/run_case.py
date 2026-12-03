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
    return {
        "spec_version": "1.0",
        "case_id": case_id,
        "figure": {"type": "chart", "preset": "journal_2col",
                   "panel_label": "a",
                   "footnote": "Source: bound data file (auto skeleton, "
                               "agent refines axes/legend)"},
        "entities": [], "relations": [], "groups": [],
        "legend": {"categories": []},
        "chart": {"data_file": data_file, "kind": "bar",
                  "x": None, "y": []},
        "annotations": [], "layout": {}}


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
    is_edit = bool(find_svgs(input_d))
    if skeleton_or_empty(spec_p):
        if is_edit:
            exceptions.append("input contains SVG: edit task - auto "
                              "extraction skipped; follow "
                              "references/edit_flow.md")
        else:
            corpus = auto_extract.load_corpus(parsed_d, input_d)
            spec = auto_extract.auto_extract(case, corpus, exceptions)
            if not (spec.get("entities") or spec.get("relations")):
                data = find_data_files(input_d)
                if data:
                    spec = chart_skeleton(case_id,
                                          os.path.abspath(data[0]))
                    exceptions.append(
                        "no entity/relation content extracted; data file "
                        "found - chart skeleton bound to %s; agent must "
                        "set chart x/y/labels from the task"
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
    run_step("validate_spec.py",
             ["--spec", spec_p, "--corpus", parsed_d, "--corpus", input_d,
              "--report", val_rep_p], exceptions, "validate_spec")
    fig_d = os.path.join(out_d, "figure")
    ren_rep_p = os.path.join(check_d, "render_report.json")
    if not is_edit:
        run_step("render_figure.py",
                 ["--spec", spec_p, "--outdir", fig_d,
                  "--report", ren_rep_p], exceptions, "render_figure")
    exp_rep_p = os.path.join(check_d, "export_report.json")
    fig_ready = os.path.isdir(fig_d) and bool(os.listdir(fig_d))
    if fig_ready:
        run_step("export_check.py",
                 ["--spec", spec_p, "--figdir", fig_d, "--corpus",
                  parsed_d, "--corpus", input_d, "--report", exp_rep_p],
                 exceptions, "export_check")

    # 6. assemble formula-compliant result.json
    reports = {"validate": read_json(val_rep_p, default=None),
               "render": read_json(ren_rep_p, default=None),
               "export": read_json(exp_rep_p, default=None)}
    answers = read_json(os.path.join(work_d, "answers.json"),
                        default=None)
    final = assemble_result.assemble(
        case_p, spec_p, fig_d, reports, out_d, [parsed_d, input_d],
        answers=answers,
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
    eprint("[next] 审阅 work/figure_spec.json 与 content_map 对照材料"
           "（修 quote/补漏/调布局）后重跑: validate_spec -> "
           "render_figure -> export_check -> assemble_result；"
           "改图任务按 references/edit_flow.md 执行")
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
