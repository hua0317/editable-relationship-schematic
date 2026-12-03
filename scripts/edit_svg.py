#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Source-preserving SVG edit - change only what the task asks, keep the
rest of the figure byte-structural identical, and prove it.

Two edit paths (choose per task):

A. spec-level edit (PREFERRED when figure_spec.json exists): edit the
   spec (labels, colors, data bindings) and re-run render_figure.py -
   legend, layout and exports update together.
B. direct SVG edit (this script) for tasks that hand you an existing
   SVG: apply explicit operations by element id/gid or by exact text
   match.  All other elements are verified unchanged (count + content
   hash), and a change record is written for review.

ops.json format:
[
  {"op": "set_text",   "target": {"id": "entities/e2/label"},
   "value": "New label", "reason": "task asks rename"},
  {"op": "set_text",   "target": {"text": "Old label"}, "value": "New"},
  {"op": "set_fill",   "target": {"id": "legend/category_kinase"},
   "value": "#0072B2"},
  {"op": "set_stroke", "target": {"id": "relations/r3"}, "value": "#D55E00"},
  {"op": "set_font_size", "target": {"id": "entities/e1/label"},
   "value": "7"},
  {"op": "translate",  "target": {"id": "entities/e4"},
   "dx": 5.0, "dy": -3.0}
]

After editing, re-export PNG/PDF with the first REAL renderer found
(cairosvg -> rsvg-convert -> inkscape -> chromium headless); if none
exists the script says so honestly instead of fabricating an export.

Usage:
  python edit_svg.py --svg figure.svg --ops ops.json \
      --out /app/output/figure/figure_edited.svg \
      --export-dir /app/output/figure \
      --report /app/work/check/edit_report.json
"""
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (eprint, read_json, read_text, sha1_text, write_json,
                    write_text)

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"

# namespaces commonly present in real-world SVG (Inkscape etc.) -
# register every namespace the SOURCE declares so prefixes survive
# re-serialisation instead of being rewritten as ns0/ns1/...
KNOWN_NS = {
    "": SVG,
    "xlink": XLINK,
    "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.0.dtd",
    "inkscape": "http://www.inkscape.org/namespaces/inkscape",
    "dc": "http://purl.org/dc/elements/1.1/",
    "cc": "http://creativecommons.org/ns#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
}


def register_namespaces(src_text):
    import re
    for prefix, uri in KNOWN_NS.items():
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            pass
    for m in re.finditer(r'xmlns(?::([A-Za-z_][\w.-]*))?="([^"]+)"',
                         src_text):
        prefix = m.group(1) or ""
        uri = m.group(2)
        if prefix.lower().startswith("xml") and prefix != "":
            continue
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            pass


def parse_svg_preserving(src_text):
    """Parse SVG keeping comments (e.g. provenance) and PIs."""
    register_namespaces(src_text)
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True,
                                                insert_pis=True))
    return ET.fromstring(src_text, parser=parser)


def svg_head(src_text):
    """Everything before the root <svg tag: XML declaration, DOCTYPE,
    leading comments - reused verbatim on output."""
    i = src_text.find("<svg")
    if i <= 0:
        return '<?xml version="1.0" encoding="UTF-8"?>\n'
    head = src_text[:i].strip()
    return (head + "\n") if head else \
        '<?xml version="1.0" encoding="UTF-8"?>\n'


def iter_elements(root):
    return list(root.iter())


def find_target(root, target):
    tid = target.get("id")
    ttext = target.get("text")
    if tid:
        for el in iter_elements(root):
            if el.get("id") == tid or el.get("gid") == tid:
                return el
        # hierarchical gid like "entities/e1/label": match text child
        for el in iter_elements(root):
            if (el.get("id") or "").endswith("/" + tid):
                return el
        return None
    if ttext is not None:
        for el in iter_elements(root):
            if el.tag in ("{%s}text" % SVG, "text") and \
                    "".join(el.itertext()).strip() == ttext.strip():
                return el
        for el in iter_elements(root):
            for tspan in el.iter("{%s}tspan" % SVG):
                if "".join(tspan.itertext()).strip() == ttext.strip():
                    return tspan
    return None


def subtree_hash(el):
    return sha1_text(ET.tostring(el, encoding="unicode"))


def apply_op(root, op):
    """Return (ok, message, element_or_None)."""
    target = op.get("target") or {}
    el = find_target(root, target)
    if el is None:
        return False, "target not found: %s" % target, None
    kind = op.get("op")
    if kind == "set_text":
        # replace text content, keep position/style attributes
        for child in list(el):
            el.remove(child)
        el.text = str(op.get("value", ""))
        return True, "text -> %r" % op.get("value"), el
    if kind in ("set_fill", "set_stroke"):
        attr = "fill" if kind == "set_fill" else "stroke"
        el.set(attr, str(op.get("value")))
        # also fix style attribute if the property lives there
        style = el.get("style")
        if style and attr + ":" in style:
            parts = [p for p in style.split(";") if p.strip()]
            parts = [p if not p.strip().startswith(attr + ":")
                     else "%s:%s" % (attr, op.get("value")) for p in parts]
            el.set("style", ";".join(parts))
        return True, "%s -> %s" % (attr, op.get("value")), el
    if kind == "set_font_size":
        el.set("font-size", str(op.get("value")))
        return True, "font-size -> %s" % op.get("value"), el
    if kind == "translate":
        dx = float(op.get("dx", 0))
        dy = float(op.get("dy", 0))
        prev = el.get("transform")
        add = "translate(%.3f,%.3f)" % (dx, dy)
        el.set("transform", (prev + " " + add) if prev else add)
        return True, "translate(%.3f,%.3f)" % (dx, dy), el
    return False, "unknown op: %s" % kind, None


def export_with_probe(svg_path, out_png, out_pdf, warnings):
    """Return the renderer actually used, or None (honest)."""
    try:
        import cairosvg
        cairosvg.svg2png(url=svg_path, write_to=out_png, dpi=300)
        cairosvg.svg2pdf(url=svg_path, write_to=out_pdf)
        return "cairosvg"
    except ImportError:
        pass
    except Exception as exc:
        warnings.append("cairosvg present but failed: %s" % exc)
    for exe, args_png, args_pdf in (
        ("rsvg-convert",
         ["rsvg-convert", "-d", "300", "-p", "300", "-f", "png",
          "-o", out_png, svg_path],
         ["rsvg-convert", "-f", "pdf", "-o", out_pdf, svg_path]),
        ("inkscape",
         ["inkscape", svg_path, "--export-type=png",
          "--export-filename=%s" % out_png, "--export-dpi=300"],
         ["inkscape", svg_path, "--export-type=pdf",
          "--export-filename=%s" % out_pdf]),
    ):
        if shutil.which(exe):
            try:
                subprocess.run(args_png, check=True, capture_output=True,
                               timeout=120)
                subprocess.run(args_pdf, check=True, capture_output=True,
                               timeout=120)
                return exe
            except Exception as exc:
                warnings.append("%s export failed: %s" % (exe, exc))
    for exe in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        if shutil.which(exe):
            try:
                subprocess.run([exe, "--headless", "--disable-gpu",
                                "--screenshot=%s" % out_png,
                                "--window-size=2400,1800",
                                "file://%s" % os.path.abspath(svg_path)],
                               check=True, capture_output=True, timeout=120)
                subprocess.run([exe, "--headless", "--disable-gpu",
                                "--print-to-pdf=%s" % out_pdf,
                                "--no-pdf-header-footer",
                                "file://%s" % os.path.abspath(svg_path)],
                               check=True, capture_output=True, timeout=120)
                return exe + " (headless)"
            except Exception as exc:
                warnings.append("%s headless export failed: %s" % (exe, exc))
    return None


def list_elements(svg_path, texts_only=False, limit=200):
    """Print an inventory of addressable elements (id | tag | text |
    fill | stroke) so the agent can write ops.json against a THIRD-PARTY
    SVG without reading the whole file. texts_only keeps elements that
    carry text (the usual edit targets); limit caps the output so a
    large third-party SVG does not exhaust the response budget."""
    src = read_text(svg_path, default="")
    if not src:
        eprint("[edit] cannot read %s" % svg_path)
        return 2
    try:
        root = parse_svg_preserving(src)
    except Exception as exc:
        eprint("[edit] cannot parse %s: %s" % (svg_path, exc))
        return 2
    n = total = 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue   # comments / processing instructions
        elid = el.get("id")
        tag = el.tag.split("}")[-1] if "}" in el.tag else el.tag
        txt = (el.text or "").strip().replace("\n", " ")
        if not elid and tag != "text":
            continue
        if texts_only and not txt:
            continue
        total += 1
        if n >= limit:
            continue
        eprint("%s | %s | text='%s' | fill=%s | stroke=%s"
               % (elid or "(no-id)", tag, txt[:60],
                  (el.get("fill") or "")[:24],
                  (el.get("stroke") or "")[:24]))
        n += 1
    eprint("[edit] %d/%d addressable elements listed in %s%s"
           % (n, total, svg_path,
              " (use --limit N for more)" if total > n else ""))
    return 0


def main(argv):
    svg = ops_p = out = report = export_dir = None
    list_mode = texts_only = False
    limit = 200
    for i, a in enumerate(argv):
        if a == "--svg" and i + 1 < len(argv):
            svg = argv[i + 1]
        elif a == "--ops" and i + 1 < len(argv):
            ops_p = argv[i + 1]
        elif a == "--out" and i + 1 < len(argv):
            out = argv[i + 1]
        elif a == "--report" and i + 1 < len(argv):
            report = argv[i + 1]
        elif a == "--export-dir" and i + 1 < len(argv):
            export_dir = argv[i + 1]
        elif a == "--list":
            list_mode = True
        elif a == "--texts":
            texts_only = True
        elif a == "--limit" and i + 1 < len(argv):
            try:
                limit = int(argv[i + 1])
            except ValueError:
                limit = 200
    if list_mode:
        if not svg:
            eprint("usage: edit_svg.py --svg figure.svg --list "
                   "[--texts] [--limit N]")
            return 2
        return list_elements(svg, texts_only=texts_only, limit=limit)
    if not (svg and ops_p and out):
        eprint("usage: edit_svg.py --svg figure.svg --ops ops.json --out "
               "edited.svg [--export-dir DIR] [--report R]\n"
               "       edit_svg.py --svg figure.svg --list   "
               "# inventory element ids/texts for ops.json")
        return 2
    report = report or "/app/work/check/edit_report.json"
    warnings = []

    src = read_text(svg, default="")
    if not src:
        eprint("[edit] input SVG unreadable: %s" % svg)
        return 2
    head = svg_head(src)
    root = parse_svg_preserving(src)
    before = {id(el): subtree_hash(el) for el in root.iter()}
    total_before = len(before)

    ops = read_json(ops_p, default=[])
    if not isinstance(ops, list) or not ops:
        eprint("[edit] ops file empty or not a list: %s" % ops_p)
        return 2

    results = []
    changed_ids = set()
    for i, op in enumerate(ops):
        ok, msg, el = apply_op(root, op)
        results.append({"index": i, "op": op.get("op"),
                        "target": op.get("target"),
                        "applied": ok, "detail": msg,
                        "reason": op.get("reason")})
        if ok and el is not None:
            changed_ids.add(id(el))
        elif not ok:
            warnings.append("op %d not applied: %s" % (i, msg))

    out_text = head + ET.tostring(root, encoding="unicode")
    write_text(out, out_text)

    # preservation accounting: ancestors of an edited element change too
    # (their serialization includes the edited subtree) - that is
    # expected; what must stay constant is everything NOT on an edited
    # path. We therefore report both numbers explicitly.
    after = {id(el): subtree_hash(el) for el in root.iter()}
    hash_changed = [el for el in root.iter()
                    if before.get(id(el)) != after.get(id(el))]
    preserved = sum(1 for el in root.iter()
                    if before.get(id(el)) == after.get(id(el)))
    not_applied = [r for r in results if not r["applied"]]

    export_info = {"requested": bool(export_dir)}
    if export_dir:
        os.makedirs(export_dir, exist_ok=True)
        out_png = os.path.join(export_dir, "figure_edited.png")
        out_pdf = os.path.join(export_dir, "figure_edited.pdf")
        tool = export_with_probe(out, out_png, out_pdf, warnings)
        export_info["renderer"] = tool
        export_info["files"] = {
            os.path.basename(p): os.path.getsize(p)
            for p in (out_png, out_pdf) if os.path.isfile(p)}
        if tool is None:
            warnings.append("no SVG renderer available (cairosvg/"
                            "rsvg-convert/inkscape/chromium all missing "
                            "or failed); edited SVG delivered without "
                            "raster/PDF re-export - recorded, not faked")
            export_info["renderer"] = None

    rep = {"status": "error" if not_applied else "ok",
           "input_svg": os.path.abspath(svg),
           "output_svg": os.path.abspath(out),
           "elements_total": total_before,
           "elements_changed": len(changed_ids),
           "elements_serialized_differ": len(hash_changed),
           "elements_differ_note": "edited elements plus their ancestor "
                                   "groups (ancestors re-serialize with "
                                   "the edited child inside)",
           "elements_preserved_verified": preserved,
           "ops": results, "export": export_info, "warnings": warnings}
    write_json(report, rep)
    eprint("[edit] %d/%d ops applied; %d/%d elements verified unchanged; "
           "export renderer: %s"
           % (len(results) - len(not_applied), len(results), preserved,
              total_before, export_info.get("renderer")))
    return 1 if not_applied else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
