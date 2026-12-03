#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate 2 - verify the exported figure files are editable and compliant.

Checks (error -> exit 1, warning only -> exit 0):

SVG (editable source)
  * parses as XML; contains >= 1 real <text> element (labels selectable,
    not baked into paths/bitmaps);
  * carries named layer groups (gid prefixes entities/relations|data/
    legend) so layers can be ungrouped and edited;
  * declares width/height or viewBox;
  * every font-family referenced is installed (matplotlib font_manager);
  * no raster <image> embedded (a bitmap inside the "vector" source is
    the classic un-editable failure).

PNG (raster export)
  * pixel dimensions imply >= min dpi (default 300) for the canvas size;
  * pHYs chunk dpi recorded when present.

PDF (vector export)
  * %PDF header, page count >= 1, >= 1 embedded font (BaseFont entries);
    a PDF with text converted to outlines shows no usable fonts -> error.

Consistency (re-run of the scored mappings)
  * legend categories == entity kinds / data series (from validate_spec);
  * numbers in labels/annotations traceable (from validate_spec);
  * every expected file exists and is non-empty.

Usage:
  python export_check.py --spec /app/work/figure_spec.json \
      --figdir /app/output/figure --corpus /app/work/parsed \
      --report /app/work/check/export_report.json [--min-dpi 300]
"""
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, read_json, read_text, write_json
import validate_spec

SVG_NS = "{http://www.w3.org/2000/svg}"


def check_svg(path, errors, warnings, details):
    txt = read_text(path, default="")
    if not txt:
        errors.append("SVG missing or empty: %s" % path)
        return
    try:
        root = ET.fromstring(txt)
    except ET.ParseError as exc:
        errors.append("SVG does not parse as XML: %s" % exc)
        return
    texts = [el for el in root.iter() if el.tag == SVG_NS + "text"
             or el.tag == "text"]
    if not texts:
        errors.append("SVG contains no <text> elements - labels are not "
                      "selectable/editable (text-as-path failure)")
    details["svg_text_elements"] = len(texts)
    images = [el for el in root.iter()
              if el.tag in (SVG_NS + "image", "image")]
    if images:
        errors.append("SVG embeds %d raster <image> element(s) - the "
                      "'vector' source is partly a bitmap" % len(images))
    gids = set()
    dup = 0
    for el in root.iter():
        gid = el.get("gid") or el.get("id")
        if gid:
            if gid in gids:
                dup += 1
            gids.add(gid)
    # colour audit: list the palette actually used and flag the classic
    # colourblind-hostile red/green category pairing (journal requirement)
    cols = {m.group(1).lower() for m in
            re.finditer(r"#([0-9a-fA-F]{6})\b", txt)}

    def hue(c):
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        if r > 180 and g < 110 and b < 110:
            return "red"
        if g > 130 and r < 110 and b < 110:
            return "green"
        return None

    classes = {hue(c) for c in cols} - {None}
    details["colors_used"] = sorted("#" + c for c in cols)[:24]
    if {"red", "green"} <= classes:
        warnings.append("SVG uses both red and green category colours "
                        "(colourblind-hostile pairing); use the "
                        "colourblind-safe palettes in templates/"
                        "palettes.json")
    # layer = any path segment of a hierarchical gid
    # ("entities/e1" and "panels/b/entities/e1" both expose "entities")
    segments = set()
    for g in gids:
        segments.update(g.split("/"))
    layers = sorted(segments)
    details["svg_layers"] = layers
    if not ({"entities", "relations"} & segments or "data" in segments):
        errors.append("SVG has no named content layers (entities/relations/"
                      "data); found: %s" % layers)
    if "legend" not in segments:
        warnings.append("SVG has no legend layer")
    if dup:
        warnings.append("SVG has %d duplicate gid/id values" % dup)
    if root.get("width") is None and root.get("viewBox") is None:
        warnings.append("SVG root declares neither width nor viewBox")
    fonts = set()
    for el in root.iter():
        ff = el.get("font-family")
        if ff:
            for part in ff.split(","):
                fonts.add(part.strip().strip("'\""))
        style = el.get("style") or ""
        for m in re.findall(r"font-family:\s*([^;]+)", style):
            for part in m.split(","):
                fonts.add(part.strip().strip("'\""))
    fonts.discard("")
    details["svg_fonts"] = sorted(fonts)
    GENERIC_FONTS = {"sans-serif", "serif", "monospace", "sans", "cursive",
                     "fantasy", "system-ui", "inherit", "none"}
    try:
        from matplotlib import font_manager
        installed = {f.name.lower() for f in font_manager.fontManager.ttflist}
        for f in sorted(fonts):
            if f.lower() in GENERIC_FONTS:
                continue
            if f.lower() not in installed:
                warnings.append("SVG references font '%s' which is not "
                                "installed on this system" % f)
    except Exception:
        if fonts:
            warnings.append("font availability not verifiable (matplotlib "
                            "missing); fonts referenced: %s" % sorted(fonts))


def png_info(path):
    with open(path, "rb") as f:
        sig = f.read(8)
        if sig != b"\x89PNG\r\n\x1a\n":
            return None
        ihdr_len = struct.unpack(">I", f.read(4))[0]
        if f.read(4) != b"IHDR" or ihdr_len < 13:
            return None
        w, h = struct.unpack(">II", f.read(8))
        f.read(ihdr_len - 8)   # rest of IHDR
        f.read(4)              # IHDR CRC
        dpi = None
        while True:
            head = f.read(8)
            if len(head) < 8:
                break
            length, ctype = struct.unpack(">I4s", head)
            data = f.read(length)
            f.read(4)          # CRC
            if ctype == b"pHYs" and length >= 9:
                xppm, _yppm, unit = struct.unpack(">IIB", data[:9])
                if unit == 1:
                    dpi = xppm * 0.0254
            if ctype == b"IEND":
                break
        return w, h, dpi


def check_png(path, canvas_mm, min_dpi, errors, warnings, details):
    if not os.path.isfile(path):
        errors.append("PNG export missing: %s" % path)
        return
    try:
        info = png_info(path)
    except Exception as exc:
        errors.append("PNG unreadable: %s" % exc)
        return
    if not info:
        errors.append("PNG header invalid: %s" % path)
        return
    w, h, dpi = info
    details["png_pixels"] = [w, h]
    details["png_dpi_tag"] = round(dpi, 1) if dpi else None
    width_mm = (canvas_mm or {}).get("width_mm")
    if width_mm:
        eff = w / (width_mm / 25.4)
        details["png_effective_dpi"] = round(eff, 1)
        if eff < min_dpi:
            errors.append("PNG effective resolution %.0f dpi < required "
                          "%d dpi" % (eff, min_dpi))
    elif dpi:
        if dpi < min_dpi:
            errors.append("PNG dpi tag %.0f < required %d" % (dpi, min_dpi))
    else:
        warnings.append("PNG dpi cannot be determined (no canvas size and "
                        "no pHYs tag); resolution compliance unverified")
    # pixel sanity: the export must not be a blank canvas (Pillow only;
    # absence degrades to a note, not a failure)
    try:
        from PIL import Image
        with Image.open(path) as im:
            im.thumbnail((96, 96))
            px = list(im.convert("L").getdata())
        nonbg = sum(1 for v in px if v < 245) / max(len(px), 1)
        details["png_nonbg_ratio"] = round(nonbg, 4)
        if nonbg < 0.01:
            errors.append("PNG is essentially blank (non-background "
                          "pixel ratio %.4f < 0.01)" % nonbg)
    except ImportError:
        details["png_nonbg_ratio"] = None
    except Exception as exc:
        warnings.append("PNG pixel check failed: %s" % exc)


def check_pdf(path, errors, warnings, details):
    if not os.path.isfile(path):
        errors.append("PDF export missing: %s" % path)
        return
    raw = b""
    with open(path, "rb") as f:
        raw = f.read()
    if not raw.startswith(b"%PDF"):
        errors.append("PDF header invalid: %s" % path)
        return
    pages = len(re.findall(rb"/Type\s*/Page[^s]", raw))
    details["pdf_pages"] = pages
    if pages < 1:
        errors.append("PDF has no pages")
    fonts = sorted({m.decode("latin1") for m in
                    re.findall(rb"/BaseFont\s*/([A-Za-z0-9+\-_]+)", raw)})
    details["pdf_fonts"] = fonts
    if not fonts:
        errors.append("PDF embeds no fonts (text likely outlined or "
                      "missing) - fails font-embedding compliance")


def check_eps(path, errors, warnings, details):
    if not os.path.isfile(path):
        details["eps"] = "not present"
        return
    with open(path, "rb") as f:
        head = f.read(64)
    if not head.startswith(b"%!PS-Adobe"):
        errors.append("EPS header invalid: %s" % path)
        return
    raw = open(path, "rb").read()
    fonts = sorted({m.decode("latin1") for m in
                    re.findall(rb"/FontName\s*/([A-Za-z0-9+\-_]+)", raw)})
    details["eps_fonts"] = fonts[:20]
    if not fonts:
        warnings.append("EPS declares no embedded fonts (/FontName "
                        "missing)")


def check_tiff(path, min_dpi, errors, warnings, details):
    if not os.path.isfile(path):
        details["tiff"] = "not present"
        return
    try:
        from PIL import Image
        with Image.open(path) as im:
            dpi = im.info.get("dpi") or im.info.get("resolution")
            details["tiff_size"] = list(im.size)
            details["tiff_dpi"] = [round(float(x), 1) for x in dpi] \
                if dpi else None
            if dpi and float(dpi[0]) < min_dpi:
                errors.append("TIFF dpi %.0f < required %d"
                              % (float(dpi[0]), min_dpi))
    except ImportError:
        with open(path, "rb") as f:
            sig = f.read(4)
        if sig not in (b"II*\x00", b"MM\x00*"):
            errors.append("TIFF header invalid: %s" % path)
        else:
            warnings.append("Pillow unavailable; TIFF dpi not verified "
                            "(header ok)")


def check_export(spec_path, figdir, corpus_dirs, report_path, min_dpi=300,
                 svg_p=None, png_p=None, pdf_p=None):
    errors, warnings, details = [], [], {}
    spec = read_json(spec_path, default=None) if spec_path else None
    if spec_path and spec is None:
        errors.append("spec unreadable: %s" % spec_path)
    canvas = {}
    render_rep = None
    for cand in (os.path.join(os.path.dirname(report_path),
                              "render_report.json"),
                 os.path.join(figdir, "render_report.json")):
        if os.path.isfile(cand):
            render_rep = read_json(cand, default=None)
            break
    if render_rep:
        canvas = render_rep.get("canvas") or {}
        details["font_actual"] = render_rep.get("font_actual")
        lw = canvas.get("line_pt")
        if lw is not None and float(lw) < 0.5:
            warnings.append("line width %.2f pt is below the common "
                            "journal minimum of 0.5 pt" % float(lw))
        elif lw is not None:
            details["line_pt"] = lw
        for w in render_rep.get("warnings") or []:
            if str(w).startswith("layout ERROR: "):
                errors.append(str(w))
            else:
                warnings.append("render: %s" % w)
    audit_p = os.path.join(figdir, "layout_audit.json")
    if os.path.isfile(audit_p):
        audit = read_json(audit_p, default={}) or {}
        for msg in audit.get("errors") or []:
            if ("layout audit: " + msg) not in errors:
                errors.append("layout audit: " + msg)
        for msg in audit.get("warnings") or []:
            warnings.append("layout audit: " + msg)
        details["layout_audit"] = audit.get("stats")
    if not canvas.get("width_mm") and spec is not None:
        # fall back to the spec's own width / preset so the dpi check
        # still runs when the render report is not alongside
        canvas["width_mm"] = (spec.get("figure") or {}).get("width_mm")
        if not canvas.get("width_mm"):
            try:
                from render_figure import load_presets
                presets = load_presets().get("presets") or {}
                pname = (spec.get("figure") or {}).get(
                    "preset", "journal_2col")
                canvas["width_mm"] = (presets.get(pname) or {}).get(
                    "width_mm")
            except Exception:
                pass
        if canvas.get("width_mm"):
            details["canvas_width_from"] = "spec/preset fallback"

    svg_p = svg_p or os.path.join(figdir, "figure.svg")
    png_p = png_p or os.path.join(figdir, "figure.png")
    pdf_p = pdf_p or os.path.join(figdir, "figure.pdf")
    check_svg(svg_p, errors, warnings, details)
    check_png(png_p, canvas, min_dpi, errors, warnings, details)
    check_pdf(pdf_p, errors, warnings, details)
    check_eps(os.path.join(figdir, "figure.eps"), errors, warnings,
              details)
    check_tiff(os.path.join(figdir, "figure.tiff"), min_dpi, errors,
               warnings, details)
    for p in (svg_p, png_p, pdf_p):
        if os.path.isfile(p) and os.path.getsize(p) == 0:
            errors.append("empty export file: %s" % p)
    if not os.path.isfile(os.path.join(figdir, "figure_spec.json")) \
            and spec is not None:
        warnings.append("figure_spec.json not copied next to exports; the "
                        "editable master source should travel with them")

    # consistency re-run (scored mappings must hold at export time)
    if spec is not None:
        vrep_path = os.path.join(os.path.dirname(report_path),
                                 "validate_at_export.json")
        rc = validate_spec.validate(spec_path, corpus_dirs, vrep_path)
        vrep = read_json(vrep_path, default={}) or {}
        if rc != 0:
            errors.extend("export-time validation: %s" % e
                          for e in vrep.get("errors") or [])
        warnings.extend("export-time validation: %s" % w
                        for w in vrep.get("warnings") or [])

    rep = {"status": "error" if errors else "pass",
           "figdir": os.path.abspath(figdir),
           "min_dpi_required": min_dpi,
           "details": details, "errors": errors, "warnings": warnings}
    write_json(report_path, rep)
    eprint("[export_check] %s: %d errors, %d warnings"
           % (rep["status"], len(errors), len(warnings)))
    for e in errors:
        eprint("  ERROR: %s" % e)
    for w in warnings:
        eprint("  WARNING: %s" % w)
    if errors:
        eprint("[next] 按上方 ERROR 修正（spec/布局/字体/dpi）后从 "
               "render_figure.py 重跑，再复检")
    else:
        eprint("[next] 填 /app/work/answers.json（evidence 每条含 "
               "claim+source_file+quote）-> python3 scripts/"
               "build_result.py --case /input/case.json --answers "
               "/app/work/answers.json --outdir /app/output "
               "--include /app/work/er_list.md")
    return 1 if errors else 0


def main(argv):
    spec = figdir = report = None
    svg_p = png_p = pdf_p = None
    corpus = []
    min_dpi = 300
    for i, a in enumerate(argv):
        if a == "--spec" and i + 1 < len(argv):
            spec = argv[i + 1]
        elif a == "--figdir" and i + 1 < len(argv):
            figdir = argv[i + 1]
        elif a == "--report" and i + 1 < len(argv):
            report = argv[i + 1]
        elif a == "--corpus" and i + 1 < len(argv):
            corpus.append(argv[i + 1])
        elif a == "--min-dpi" and i + 1 < len(argv):
            min_dpi = int(argv[i + 1])
        elif a == "--svg" and i + 1 < len(argv):
            svg_p = argv[i + 1]
        elif a == "--png" and i + 1 < len(argv):
            png_p = argv[i + 1]
        elif a == "--pdf" and i + 1 < len(argv):
            pdf_p = argv[i + 1]
    figdir = figdir or (os.path.dirname(os.path.abspath(svg_p))
                        if svg_p else None)
    if not (spec or svg_p) or not figdir:
        eprint("usage: export_check.py --spec figure_spec.json --figdir "
               "/app/output/figure [--corpus DIR] [--report R] "
               "[--min-dpi 300]  |  --svg edited.svg --png e.png "
               "--pdf e.pdf [--spec figure_spec.json]")
        return 2
    report = report or "/app/work/check/export_report.json"
    return check_export(spec, figdir, corpus or ["/app/work/parsed",
                                                 "/input"],
                        report, min_dpi,
                        svg_p=svg_p, png_p=png_p, pdf_p=pdf_p)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
