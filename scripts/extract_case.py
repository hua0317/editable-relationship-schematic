#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 1 - inventory the case, extract source text, probe the toolchain.

What it does (all stdlib + optional backends, every gap is a warning not
a crash):

* reads /input/case.json and /input/task.md, records case_id and the
  output_contract field names (they drive build_result.py later);
* recursively inventories /input materials and classifies each file by
  role: paper PDF / data table / vector source (SVG) / bitmap sketch /
  text / other.  Actual files are the ground truth - never trust names;
* extracts PDF text (pdftotext -> PyMuPDF -> pypdf, first available)
  into parsed/<name>.txt with <!-- pN --> page markers;
* dumps long text fields embedded in case.json into case_fields/;
* probes the drawing toolchain (python, matplotlib, numpy, PIL, pandas,
  cairosvg, rsvg-convert, inkscape, chromium, pdftotext) and writes
  tools.json so later stages can pick real, verified paths only;
* copies environment/resources.yaml into parsed/ when it can be found;
* writes an honest STUB /app/output/result.json (all contract fields
  null, status "partial") so a budget-exhausted run still delivers a
  valid structured result; build_result.py overwrites it at the end;
* writes a workorder skeleton (figure_spec.json template + er_list.md)
  prefilled with case_id for the agent to complete.

Usage:
  python extract_case.py --case /input/case.json --input /input \
      --outdir /app/work/parsed --workdir /app/work --output /app/output
"""
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (eprint, now_iso, read_json, read_text, write_json,
                    write_text)

TEXT_EXT = {".md", ".txt", ".tex", ".rst", ".html", ".htm"}
DATA_EXT = {".csv", ".tsv", ".json", ".jsonl", ".xlsx", ".xls"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"}
VEC_EXT = {".svg", ".eps", ".pdf"}
MAX_INLINE_FIELD = 4000   # chars; longer strings go to case_fields/
MAX_DATA_READ = 2 * 1024 * 1024


def classify(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return "paper_or_figure_pdf"
    if ext == ".svg":
        return "vector_source"
    if ext == ".eps":
        return "vector_source_eps"
    if ext in DATA_EXT:
        return "data_table"
    if ext in IMG_EXT:
        return "bitmap_sketch"
    if ext in TEXT_EXT:
        return "text_material"
    return "other"


def extract_pdf_text(pdf_path, out_txt, tools):
    """Try pdftotext, then PyMuPDF, then pypdf. Returns (backend, pages)."""
    if shutil.which("pdftotext"):
        try:
            subprocess.run(["pdftotext", "-enc", "UTF-8", pdf_path, out_txt],
                           check=True, capture_output=True, timeout=120)
            if os.path.isfile(out_txt) and os.path.getsize(out_txt) > 0:
                return "pdftotext", None
        except Exception as exc:
            eprint("[extract] pdftotext failed on %s: %s" % (pdf_path, exc))
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(pdf_path)
        parts = []
        for i, page in enumerate(doc):
            parts.append("<!-- p%d -->\n\n%s" % (i + 1, page.get_text()))
        write_text(out_txt, "\n\n".join(parts))
        return "pymupdf", doc.page_count
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        parts = []
        for i, page in enumerate(reader.pages):
            parts.append("<!-- p%d -->\n\n%s"
                         % (i + 1, page.extract_text() or ""))
        write_text(out_txt, "\n\n".join(parts))
        return "pypdf", len(reader.pages)
    except Exception as exc:
        eprint("[extract] no PDF backend worked for %s: %s" % (pdf_path, exc))
    return None, None


def probe_tools():
    tools = {"python": sys.version.split()[0]}
    for mod in ("matplotlib", "numpy", "PIL", "pandas", "cairosvg"):
        try:
            m = __import__(mod)
            tools[mod] = getattr(m, "__version__", "present")
        except Exception:
            tools[mod] = None
    for exe in ("pdftotext", "pdftoppm", "rsvg-convert", "inkscape",
                "chromium", "chromium-browser", "google-chrome", "chrome"):
        p = shutil.which(exe)
        if p:
            tools.setdefault("renderers", {})[exe] = p
    try:
        from matplotlib import font_manager
        names = sorted({f.name for f in font_manager.fontManager.ttflist})
        tools["font_count"] = len(names)
        tools["fonts_sample"] = names[:40]
    except Exception:
        tools["font_count"] = None
    return tools


def find_resources_yaml(input_dir):
    cands = [
        os.path.join(input_dir, "environment", "resources.yaml"),
        os.path.join("/app", "environment", "resources.yaml"),
        os.path.join("/input", "environment", "resources.yaml"),
        os.path.join("environment", "resources.yaml"),
    ]
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def dump_case_fields(case, outdir):
    saved = []
    def walk(obj, path):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, path + "." + k if path else k)
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, "%s[%d]" % (path, i))
        elif isinstance(obj, str) and len(obj) > MAX_INLINE_FIELD:
            fn = re.sub(r"[^A-Za-z0-9_.-]+", "_", path)[:80] + ".txt"
            write_text(os.path.join(outdir, fn), obj)
            saved.append({"field": path, "file": fn, "chars": len(obj)})
    walk(case, "")
    return saved


def main(argv):
    case_p = input_d = outdir = workdir = output = None
    for i, a in enumerate(argv):
        if a == "--case" and i + 1 < len(argv):
            case_p = argv[i + 1]
        elif a == "--input" and i + 1 < len(argv):
            input_d = argv[i + 1]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
        elif a == "--workdir" and i + 1 < len(argv):
            workdir = argv[i + 1]
        elif a == "--output" and i + 1 < len(argv):
            output = argv[i + 1]
    case_p = case_p or "/input/case.json"
    input_d = input_d or "/input"
    outdir = outdir or "/app/work/parsed"
    workdir = workdir or "/app/work"
    output = output or "/app/output"

    warnings = []
    case = read_json(case_p, default={}) or {}
    case_id = (case.get("case_id") or case.get("id")
               or case.get("caseId") or "unknown_case")
    oc = case.get("output_contract") or case.get("output-contract") or {}
    if isinstance(oc, dict):
        contract = list(oc.keys())
    elif isinstance(oc, list):
        contract = [(x.get("name") or x.get("field") or str(x))
                    if isinstance(x, dict) else str(x) for x in oc]
    elif isinstance(oc, str):
        contract = [oc]
    else:
        contract = []
    if not contract:
        warnings.append("case.json has no output_contract; result.json will "
                        "use generic fields (editable_source, exports, "
                        "provenance) - verify against task.md.")

    task_md = read_text(os.path.join(input_d, "task.md"), default="")
    if not task_md:
        warnings.append("task.md not found under %s" % input_d)

    # inventory (each material is versioned by content hash so the
    # provenance chain pins the exact source version reviewed)
    import hashlib
    materials = []
    for root, _dirs, files in os.walk(input_d):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            if os.path.abspath(p) == os.path.abspath(case_p):
                continue
            try:
                size = os.path.getsize(p)
                with open(p, "rb") as fh:
                    sha = hashlib.sha1(fh.read()).hexdigest()[:12]
            except OSError:
                continue
            materials.append({"file": os.path.relpath(p, input_d),
                              "path": p, "role": classify(p),
                              "bytes": size, "sha1": sha})
    if not materials:
        warnings.append("no material files found under %s" % input_d)

    # extract PDF text
    pdf_texts = []
    for m in materials:
        if m["role"] != "paper_or_figure_pdf":
            continue
        out_txt = os.path.join(outdir, os.path.basename(m["file"]) + ".txt")
        backend, pages = extract_pdf_text(m["path"], out_txt, {})
        if backend:
            pdf_texts.append({"file": m["file"], "backend": backend,
                              "pages": pages, "txt": out_txt})
            txt = read_text(out_txt, default="")
            if len(txt.strip()) < 200:
                warnings.append("PDF %s yielded almost no text (%d chars); "
                                "it may be a scanned/figure-only PDF - use "
                                "OCR or treat as bitmap evidence."
                                % (m["file"], len(txt.strip())))
        else:
            warnings.append("PDF text extraction failed for %s"
                            % m["file"])

    # dump inline long fields
    cf_dir = os.path.join(outdir, "case_fields")
    saved_fields = dump_case_fields(case, cf_dir)

    # copy data files' preview (head) for quick reading
    data_previews = []
    for m in materials:
        if m["role"] == "data_table" and m["bytes"] <= MAX_DATA_READ \
                and m["file"].lower().endswith((".csv", ".tsv")):
            head = read_text(m["path"], default="")[:2000]
            data_previews.append({"file": m["file"], "head": head})

    # copy small text materials into parsed corpus for quoting checks
    for m in materials:
        if m["role"] in ("text_material",) and m["bytes"] <= MAX_DATA_READ:
            dst = os.path.join(outdir, os.path.basename(m["file"]) + ".txt")
            try:
                shutil.copyfile(m["path"], dst)
            except OSError:
                pass

    tools = probe_tools()
    res_yaml = find_resources_yaml(input_d)
    if res_yaml:
        try:
            shutil.copyfile(res_yaml,
                            os.path.join(outdir, "resources.yaml"))
        except OSError:
            pass
    else:
        warnings.append("environment/resources.yaml not found; tool "
                        "assumptions rely on live probe only (tools.json).")

    summary = {
        "case_id": case_id,
        "extracted_at": now_iso(),
        "output_contract_fields": contract,
        "task_md_chars": len(task_md),
        "materials": materials,
        "pdf_texts": pdf_texts,
        "case_fields_saved": saved_fields,
        "data_previews": data_previews,
        "tools": tools,
        "warnings": warnings,
    }
    write_json(os.path.join(outdir, "summary.json"), summary)
    write_json(os.path.join(outdir, "tools.json"), tools)

    # workorder skeleton
    spec_skeleton = {
        "spec_version": "1.0",
        "case_id": case_id,
        "figure": {
            "type": "schematic",
            "preset": "journal_2col",
            "orientation": "LR",
            "panel_label": "",
            "footnote": ""
        },
        "entities": [],
        "relations": [],
        "groups": [],
        "legend": {"categories": [], "show_relation_glyphs": True},
        "chart": None,
        "annotations": [],
        "layout": {}
    }
    # skeletons are written only when absent - re-running extract_case
    # must never destroy a filled-in workorder
    spec_out = os.path.join(workdir, "figure_spec.json")
    if os.path.isfile(spec_out):
        warnings.append("figure_spec.json already exists; skeleton not "
                        "overwritten (re-run safety)")
    else:
        write_json(spec_out, spec_skeleton)

    # answers skeleton: every output_contract field present so the agent
    # only fills content and never rebuilds the structure (malformed
    # result fields are a top assembly-stage failure)
    def field_skeleton(fname):
        low = fname.lower()
        if "edit" in low or "source" in low or "svg" in low:
            return {"spec": "figure/figure_spec.json",
                    "svg": "figure/figure.svg",
                    "layers": ["entities", "relations", "groups",
                               "legend", "annotations"],
                    "editable_text": True}
        if "export" in low or "pdf" in low or "png" in low:
            return {"svg": "figure/figure.svg", "pdf": "figure/figure.pdf",
                    "png": "figure/figure.png",
                    "checks": "@file:/app/work/check/export_report.json"}
        if "provenance" in low or "record" in low or "trace" in low:
            return {"er_list": "@file:/app/work/er_list.md",
                    "validate": "@file:/app/work/check/validate_report.json"}
        return None
    answers_skeleton = {
        "status": "partial",
        "result": {f: field_skeleton(f) for f in
                   (contract or ["editable_source", "exports",
                                 "provenance"])},
        "evidence": [],
        "sources": [],
        "uncertainties": [],
        "human_confirm": [],
        "notes": "",
        "change_log": []
    }
    ans_out = os.path.join(workdir, "answers.json")
    if os.path.isfile(ans_out):
        warnings.append("answers.json already exists; skeleton not "
                        "overwritten (re-run safety)")
    else:
        write_json(ans_out, answers_skeleton)
    er_out = os.path.join(workdir, "er_list.md")
    if os.path.isfile(er_out):
        warnings.append("er_list.md already exists; skeleton not "
                        "overwritten (re-run safety)")
    else:
        ver_rows = "\n".join(
            "| %s | %d | `%s` |" % (m["file"], m["bytes"], m["sha1"])
            for m in materials)
        write_text(er_out, (
            "# 实体—关系清单（案例 %s）\n\n"
            "## 材料版本（内容哈希，复核时据此锁定来源版本）\n\n"
            "| 文件 | 字节 | sha1(前12位) |\n|------|------|---------------|\n%s\n\n"
            "## 登记\n\n"
            "| id | 实体/关系 | 类型 | 方向 | 来源文件 | 页/位置 | 逐字 quote |\n"
            "|----|-----------|------|------|----------|---------|------------|\n"
            "\n<!-- 每个进入图面的实体、关系、数值、单位在此登记后再画图 -->\n"
            % (case_id, ver_rows)))

    # honest stub result.json
    if output:
        stub = {
            "case_id": case_id,
            "status": "partial",
            "result": {f: None for f in
                       (contract or ["editable_source", "exports",
                                     "provenance"])},
            "evidence": [],
            "sources": [],
            "uncertainties": ["stub written by extract_case.py before the "
                              "figure was built; replace via "
                              "build_result.py"] + warnings,
            "human_confirm": [],
            "notes": "stage 1 complete: inputs inventoried, toolchain "
                     "probed; figure not yet rendered.",
            "change_log": [{"ts": now_iso(),
                            "event": "stub result.json (extract_case.py)"}],
        }
        write_json(os.path.join(output, "result.json"), stub)

    eprint("[extract] case_id=%s materials=%d pdfs=%d warnings=%d"
           % (case_id, len(materials), len(pdf_texts), len(warnings)))
    for w in warnings:
        eprint("  WARNING: %s" % w)
    eprint("[next] 读 parsed/summary.json 与任务文本 -> 填 /app/work/"
           "er_list.md 与 figure_spec.json（大 spec 用 spec_parts/ 分片 + "
           "merge_spec.py）-> python3 scripts/validate_spec.py --spec "
           "/app/work/figure_spec.json --corpus /app/work/parsed "
           "--corpus /input --report /app/work/check/"
           "validate_report.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
