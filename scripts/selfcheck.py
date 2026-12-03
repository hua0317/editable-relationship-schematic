#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-contained regression suite for the schematic skill (synthetic
fixtures only - NO platform case data is used or needed).

Builds a tiny synthetic source corpus + data table in a temporary
directory and asserts:

  * a compliant figure_spec passes validate_spec (exit 0);
  * each mutated bad spec fails with exit 1 and the expected error class;
  * when matplotlib is available: render + export_check pass for both a
    schematic and a chart, and a low-DPI PNG is rejected;
  * edit_svg.py applies ops and reports preserved elements.

Usage:
  python3 selfcheck.py            # exit 0 when every case behaves as expected
"""
import copy
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, read_json, write_json, write_text

HERE = os.path.dirname(os.path.abspath(__file__))

CORPUS = """Synthetic fixture pathway description (not a real paper).
After 2 h of stimulation, KinaseA phosphorylates FactorB in the cytoplasm.
ProteinC inhibits FactorB. ComplexD binds FactorB. Treatment used 12.5 uM
of the synthetic ligand LigandE. LigandE activates ReceptorF, and
ReceptorF activates KinaseA.
"""

CSV = """time_h,treatment,signal
0,control,0.9
2,control,1.1
4,control,1.3
0,drug,1.0
2,drug,2.1
4,drug,2.8
"""


def good_spec(corpus_dir, data_csv):
    return {
        "spec_version": "1.0",
        "case_id": "selfcheck-fixture",
        "figure": {"type": "schematic", "preset": "journal_2col",
                   "orientation": "LR", "panel_label": "a",
                   "footnote": "Source: materials.txt (synthetic fixture)"},
        "entities": [
            {"id": "e1", "label": "LigandE", "kind": "ligand",
             "source": {"file": "materials.txt",
                        "quote": "synthetic ligand LigandE"}},
            {"id": "e2", "label": "ReceptorF", "kind": "receptor",
             "source": {"file": "materials.txt",
                        "quote": "LigandE activates ReceptorF"}},
            {"id": "e3", "label": "KinaseA", "kind": "kinase",
             "source": {"file": "materials.txt",
                        "quote": "ReceptorF activates KinaseA"}},
            {"id": "e4", "label": "FactorB", "kind": "TF",
             "source": {"file": "materials.txt",
                        "quote": "phosphorylates FactorB"}},
            {"id": "e5", "label": "ProteinC", "kind": "inhibitor",
             "source": {"file": "materials.txt",
                        "quote": "ProteinC inhibits FactorB"}},
            {"id": "e6", "label": "ComplexD", "kind": "complex",
             "source": {"file": "materials.txt",
                        "quote": "ComplexD binds FactorB"}},
        ],
        "relations": [
            {"id": "r1", "type": "activates", "from": "e1", "to": "e2",
             "source": {"file": "materials.txt",
                        "quote": "LigandE activates ReceptorF"}},
            {"id": "r2", "type": "activates", "from": "e2", "to": "e3",
             "source": {"file": "materials.txt",
                        "quote": "ReceptorF activates KinaseA"}},
            {"id": "r3", "type": "phosphorylates", "from": "e3", "to": "e4",
             "label": "P",
             "source": {"file": "materials.txt",
                        "quote": "KinaseA phosphorylates FactorB"}},
            {"id": "r4", "type": "inhibits", "from": "e5", "to": "e4",
             "source": {"file": "materials.txt",
                        "quote": "ProteinC inhibits FactorB"}},
            {"id": "r5", "type": "binds", "from": "e6", "to": "e4",
             "source": {"file": "materials.txt",
                        "quote": "ComplexD binds FactorB"}},
        ],
        "groups": [
            {"id": "g1", "label": "Cytoplasm", "members": ["e3", "e4"],
             "source": {"file": "materials.txt",
                        "quote": "in the cytoplasm"}},
        ],
        "legend": {"categories": [], "show_relation_glyphs": True},
        "chart": None,
        "annotations": [
            {"id": "a1", "text": "stimulated 2 h",
             "source": {"file": "materials.txt",
                        "quote": "After 2 h of stimulation"}},
        ],
        "layout": {},
    }


def chart_spec(data_csv):
    return {
        "spec_version": "1.0",
        "case_id": "selfcheck-fixture",
        "figure": {"type": "chart", "preset": "journal_1col"},
        "entities": [], "relations": [], "groups": [],
        "legend": {"categories": [], "show_relation_glyphs": False},
        "chart": {"kind": "line", "data_file": data_csv,
                  "x": "time_h", "y": ["signal"], "series": "treatment",
                  "xlabel": "Time (h)", "ylabel": "Signal (a.u.)",
                  "units": {"x": "h", "y": "a.u."}},
        "annotations": [], "layout": {},
    }


def run(script, args):
    return subprocess.run([sys.executable, os.path.join(HERE, script)]
                          + args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def make_png(path, w, h, dpi=72):
    """Minimal valid PNG (stdlib only) for negative export tests."""
    def chunk(ctype, data):
        c = struct.pack(">I", len(data)) + ctype + data
        return c + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    ppm = int(dpi / 0.0254)
    phys = struct.pack(">IIB", ppm, ppm, 1)
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * w for _ in range(h))
    idat = zlib.compress(raw)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                + chunk(b"pHYs", phys) + chunk(b"IDAT", idat)
                + chunk(b"IEND", b""))


def main():
    tmp = tempfile.mkdtemp(prefix="schem_selfcheck_")
    corpus_dir = os.path.join(tmp, "parsed")
    os.makedirs(corpus_dir)
    write_text(os.path.join(corpus_dir, "materials.txt"), CORPUS)
    data_csv = os.path.join(tmp, "data.csv")
    write_text(data_csv, CSV)
    check_dir = os.path.join(tmp, "check")
    os.makedirs(check_dir)

    failures = []

    def expect(name, rc, want_rc, want_text=None, stderr=""):
        ok = (rc == want_rc)
        if want_text and want_text not in stderr:
            ok = False
        status = "OK " if ok else "FAIL"
        eprint("[%s] %s (rc=%s, want rc=%s)" % (status, name, rc, want_rc))
        if not ok:
            failures.append((name, rc, stderr[:400]))

    spec_p = os.path.join(tmp, "figure_spec.json")
    write_json(spec_p, good_spec(corpus_dir, data_csv))

    # 1. positive validation
    r = run("validate_spec.py", ["--spec", spec_p, "--corpus", corpus_dir,
                                 "--report",
                                 os.path.join(check_dir, "v_pos.json")])
    expect("validate positive", r.returncode, 0, None,
           r.stderr or "")

    # 2. negative validations
    negs = [
        ("phantom quote", lambda s: s["entities"][0]["source"].update(
            {"quote": "this sentence does not exist anywhere"}),
         "quote NOT found"),
        ("phantom number", lambda s: s["entities"][3].update(
            {"label": "FactorB at 48 h"}), "not traceable"),
        ("bad relation type", lambda s: s["relations"][0].update(
            {"type": "upregulates"}), "controlled vocabulary"),
        ("containment as edge", lambda s: s["relations"][0].update(
            {"type": "part_of"}), "containment"),
        ("dangling endpoint", lambda s: s["relations"][0].update(
            {"to": "e99"}), "does not reference"),
        ("legend mismatch", lambda s: s["legend"].update(
            {"categories": [{"label": "ligand", "color": "#0072B2"}]}),
         "do not match entity kinds"),
        ("duplicate colors", lambda s: s["legend"].update(
            {"categories": [
                {"label": "ligand", "color": "#0072B2"},
                {"label": "receptor", "color": "#0072B2"},
                {"label": "kinase", "color": "#009E73"},
                {"label": "TF", "color": "#D55E00"},
                {"label": "inhibitor", "color": "#CC79A7"},
                {"label": "complex", "color": "#56B4E9"}]}),
         "not unique"),
        ("group member missing", lambda s: s["groups"][0]["members"].append(
            "e42"), "not a declared entity"),
        ("no source quote", lambda s: s["entities"][1].update(
            {"source": {"file": "materials.txt"}}), "no verbatim"),
        ("quote error suggests closest corpus line",
         lambda s: s["entities"][1].update(
             {"source": {"file": "materials.txt",
                         "quote": "LigandE strongly activates ReceptorF"}}),
         "closest"),
        ("group parent missing", lambda s: s["groups"][0].update(
            {"parent": "g99"}), "not a declared group"),
        ("group parent cycle", lambda s: (
            s["groups"][0].update({"parent": "g2"}),
            s["groups"].append(
                {"id": "g2", "label": "Outer", "parent": "g1",
                 "members": ["e1"],
                 "source": {"file": "materials.txt",
                            "quote": "in the cytoplasm"}})),
         "parent cycle"),
    ]
    for name, mutate, text in negs:
        bad = copy.deepcopy(good_spec(corpus_dir, data_csv))
        mutate(bad)
        bp = os.path.join(tmp, "bad_spec.json")
        write_json(bp, bad)
        r = run("validate_spec.py",
                ["--spec", bp, "--corpus", corpus_dir,
                 "--report", os.path.join(check_dir, "v_neg.json")])
        expect("neg: " + name, r.returncode, 1, text, r.stderr or "")

    # chart negatives
    bad = chart_spec(data_csv)
    bad["legend"]["categories"] = [{"label": "placebo", "color": "#0072B2"},
                                   {"label": "drug", "color": "#E69F00"}]
    bp = os.path.join(tmp, "bad_chart.json")
    write_json(bp, bad)
    r = run("validate_spec.py", ["--spec", bp, "--corpus", corpus_dir,
                                 "--report",
                                 os.path.join(check_dir, "v_negc.json")])
    expect("neg: chart legend vs series", r.returncode, 1,
           "series values", r.stderr or "")

    bad = chart_spec(data_csv)
    bad["chart"]["y"] = ["nonexistent_col"]
    write_json(bp, bad)
    r = run("validate_spec.py", ["--spec", bp, "--corpus", corpus_dir,
                                 "--report",
                                 os.path.join(check_dir, "v_negc2.json")])
    expect("neg: chart column missing", r.returncode, 1,
           "not in data file columns", r.stderr or "")

    # PDF-extraction tolerant quote matching (hyphenation + ligatures):
    # corpus has "phosphory-\nlates" and "ﬁrst", quote uses the joined
    # forms - must PASS via the loose secondary corpus
    hy_dir = os.path.join(tmp, "parsed_hy")
    os.makedirs(hy_dir)
    write_text(os.path.join(hy_dir, "materials.txt"),
               "KinaseA phosphory-\nlates FactorB in the ﬁrst step.\n")
    hy = {"spec_version": "1.0", "case_id": "selfcheck-hy",
          "figure": {"type": "schematic"},
          "entities": [
              {"id": "e1", "label": "KinaseA", "kind": "kinase",
               "source": {"file": "materials.txt", "quote": "KinaseA"}},
              {"id": "e2", "label": "FactorB", "kind": "TF",
               "source": {"file": "materials.txt",
                          "quote": "phosphorylates FactorB in the first "
                                   "step"}}],
          "relations": [], "groups": [], "legend": {"categories": []},
          "chart": None, "annotations": [], "layout": {}}
    hp = os.path.join(tmp, "hy_spec.json")
    write_json(hp, hy)
    r = run("validate_spec.py", ["--spec", hp, "--corpus", hy_dir,
                                 "--report",
                                 os.path.join(check_dir, "v_hy.json")])
    expect("hyphen/ligature-tolerant quote", r.returncode, 0, None,
           r.stderr or "")

    # empty spec (skeleton never filled) must be refused at both gates
    empt = {"spec_version": "1.0", "case_id": "x",
            "figure": {"type": "schematic"}, "entities": [],
            "relations": [], "groups": [], "legend": {"categories": []},
            "chart": None, "annotations": [], "layout": {}}
    xp = os.path.join(tmp, "empty_spec.json")
    write_json(xp, empt)
    r = run("validate_spec.py", ["--spec", xp, "--corpus", corpus_dir,
                                 "--report",
                                 os.path.join(check_dir, "v_empty.json")])
    expect("neg: empty spec refused (validate)", r.returncode, 1,
           "no entities", r.stderr or "")

    # JSON data file must validate like CSV (list-of-objects shape)
    jdata = os.path.join(tmp, "data.json")
    write_text(jdata, '[{"time_h": 0, "treatment": "control", "signal": 0.9},\n'
                      ' {"time_h": 2, "treatment": "control", "signal": 1.1},\n'
                      ' {"time_h": 0, "treatment": "drug", "signal": 1.0},\n'
                      ' {"time_h": 2, "treatment": "drug", "signal": 2.1}]\n')
    jc = chart_spec(jdata)
    jp = os.path.join(tmp, "json_chart.json")
    write_json(jp, jc)
    r = run("validate_spec.py", ["--spec", jp, "--corpus", corpus_dir,
                                 "--report",
                                 os.path.join(check_dir, "v_json.json")])
    expect("validate chart with JSON data file", r.returncode, 0, None,
           r.stderr or "")

    # merge_spec: fragments -> merged spec validates like the direct one
    parts_dir = os.path.join(tmp, "spec_parts")
    os.makedirs(parts_dir)
    gs = good_spec(corpus_dir, data_csv)
    write_json(os.path.join(parts_dir, "base.json"),
               {"spec_version": gs["spec_version"],
                "case_id": gs["case_id"], "figure": gs["figure"],
                "legend": gs["legend"], "chart": gs["chart"],
                "layout": gs["layout"]})
    write_json(os.path.join(parts_dir, "entities.json"), gs["entities"])
    write_json(os.path.join(parts_dir, "relations.json"),
               gs["relations"][:2])
    write_json(os.path.join(parts_dir, "groups.json"), gs["groups"])
    write_json(os.path.join(parts_dir, "annotations.json"),
               gs["annotations"])
    # a second fragment extends relations (multi-response assembly)
    write_json(os.path.join(parts_dir, "relations.json"),
               gs["relations"])   # final state = full list
    mp_out = os.path.join(tmp, "merged_spec.json")
    r = run("merge_spec.py", ["--parts", parts_dir, "--out", mp_out])
    merged = read_json(mp_out, default={}) or {}
    ok = r.returncode == 0 and len(merged.get("entities") or []) == 6 \
        and len(merged.get("relations") or []) == 5 \
        and len(merged.get("groups") or []) == 1
    eprint("[%s] merge_spec fragment assembly" % ("OK " if ok else "FAIL"))
    if not ok:
        failures.append(("merge_spec", r.returncode, r.stderr[:300]))
    r = run("validate_spec.py", ["--spec", mp_out, "--corpus", corpus_dir,
                                 "--report",
                                 os.path.join(check_dir, "v_merged.json")])
    expect("validate merged spec", r.returncode, 0, None, r.stderr or "")

    # 3. render + export_check (only when matplotlib is available)
    try:
        import matplotlib  # noqa: F401
        have_mpl = True
    except Exception:
        have_mpl = False
        eprint("[SKIP] matplotlib not available here; render/export "
               "positive tests skipped (validator tests all ran)")

    if have_mpl:
        r = run("render_figure.py",
                ["--spec", xp, "--outdir", os.path.join(tmp, "out_empty"),
                 "--report", os.path.join(check_dir, "r_empty.json")])
        expect("neg: empty spec refused (render)", r.returncode, 3,
               "REFUSED", r.stderr or "")
        for name, sp in (("schematic", spec_p),
                         ("chart", os.path.join(tmp, "chart_spec.json"))):
            if name == "chart":
                write_json(sp, chart_spec(data_csv))
            figdir = os.path.join(tmp, "out_" + name)
            r = run("render_figure.py",
                    ["--spec", sp, "--outdir", figdir,
                     "--report", os.path.join(check_dir,
                                              "r_%s.json" % name)])
            expect("render %s" % name, r.returncode, 0, None,
                   r.stderr or "")
            if name == "schematic":
                # rendered SVG must keep real text + named layers
                svg = open(os.path.join(figdir, "figure.svg"),
                           encoding="utf-8").read()
                has_text = "<text" in svg
                has_layer = "entities/e1" in svg and \
                    "relations/r4" in svg
                eprint("[%s] svg editable check (text=%s layers=%s)"
                       % ("OK " if (has_text and has_layer) else "FAIL",
                          has_text, has_layer))
                if not (has_text and has_layer):
                    failures.append(("svg editable", 0, ""))
                # EPS/TIFF exports (eps always; tiff when Pillow present)
                eps_ok = os.path.isfile(os.path.join(figdir, "figure.eps"))
                tiff_path = os.path.join(figdir, "figure.tiff")
                try:
                    import PIL.Image  # noqa: F401
                    tiff_ok = os.path.isfile(tiff_path)
                except ImportError:
                    tiff_ok = True   # honestly skipped on this machine
                eprint("[%s] eps/tiff exports (eps=%s tiff=%s)"
                       % ("OK " if (eps_ok and tiff_ok) else "FAIL",
                          eps_ok, tiff_ok))
                if not (eps_ok and tiff_ok):
                    failures.append(("eps/tiff export", 0, ""))
            r = run("export_check.py",
                    ["--spec", sp, "--figdir", figdir,
                     "--corpus", corpus_dir,
                     "--report", os.path.join(check_dir,
                                              "e_%s.json" % name)])
            expect("export_check %s" % name, r.returncode, 0, None,
                   r.stderr or "")

        # negative export: low-dpi PNG
        figdir = os.path.join(tmp, "out_schematic")
        lowpng = os.path.join(figdir, "figure.png")
        make_png(lowpng, 200, 150, dpi=72)   # 200px over 183mm = 28dpi
        r = run("export_check.py",
                ["--spec", spec_p, "--figdir", figdir,
                 "--corpus", corpus_dir,
                 "--report", os.path.join(check_dir, "e_lowdpi.json")])
        expect("neg: low-dpi PNG rejected", r.returncode, 1,
               "effective resolution", r.stderr or "")

        # CJK labels must not break rendering (font fallback chain)
        cjk = copy.deepcopy(good_spec(corpus_dir, data_csv))
        cjk["entities"][2]["label"] = "激酶KinaseA"
        cp = os.path.join(tmp, "cjk_spec.json")
        write_json(cp, cjk)
        r = run("render_figure.py",
                ["--spec", cp, "--outdir", os.path.join(tmp, "out_cjk"),
                 "--report", os.path.join(check_dir, "r_cjk.json")])
        expect("render CJK labels", r.returncode, 0, None, r.stderr or "")

        # TB (top-bottom) orientation must render
        tb = copy.deepcopy(good_spec(corpus_dir, data_csv))
        tb["figure"]["orientation"] = "TB"
        tp = os.path.join(tmp, "tb_spec.json")
        write_json(tp, tb)
        r = run("render_figure.py",
                ["--spec", tp, "--outdir", os.path.join(tmp, "out_tb"),
                 "--report", os.path.join(check_dir, "r_tb.json")])
        expect("render TB orientation", r.returncode, 0, None,
               r.stderr or "")

        # error-bar column in chart data must render
        err_csv = os.path.join(tmp, "data_err.csv")
        write_text(err_csv, "time_h,treatment,signal,signal_sd\n"
                            "0,control,0.9,0.1\n2,control,1.1,0.2\n"
                            "0,drug,1.0,0.1\n2,drug,2.1,0.3\n")
        ec = chart_spec(err_csv)
        ep = os.path.join(tmp, "err_chart.json")
        write_json(ep, ec)
        r = run("render_figure.py",
                ["--spec", ep, "--outdir", os.path.join(tmp, "out_err"),
                 "--report", os.path.join(check_dir, "r_err.json")])
        expect("render chart with error bars", r.returncode, 0, None,
               r.stderr or "")

        # multi-panel figure: schematic panel + chart panel in one figure
        mp = {"spec_version": "1.0", "case_id": "selfcheck-mp",
              "figure": {"preset": "journal_2col", "panel_grid": [1, 2]},
              "panels": [
                  {"figure": {"type": "schematic", "panel_label": "a"},
                   "entities": [
                       {"id": "e1", "label": "LigandE", "kind": "ligand",
                        "source": {"file": "materials.txt",
                                   "quote": "synthetic ligand LigandE"}},
                       {"id": "e2", "label": "ReceptorF", "kind": "receptor",
                        "source": {"file": "materials.txt",
                                   "quote": "LigandE activates ReceptorF"}}],
                   "relations": [
                       {"id": "r1", "type": "activates", "from": "e1",
                        "to": "e2",
                        "source": {"file": "materials.txt",
                                   "quote": "LigandE activates ReceptorF"}}],
                   "groups": [], "legend": {"categories": []},
                   "annotations": [], "layout": {}},
                  {"figure": {"type": "chart", "panel_label": "b"},
                   "entities": [], "relations": [], "groups": [],
                   "legend": {"categories": []},
                   "chart": {"kind": "line", "data_file": data_csv,
                             "x": "time_h", "y": ["signal"],
                             "series": "treatment",
                             "xlabel": "Time (h)",
                             "ylabel": "Signal (a.u.)",
                             "units": {"x": "h", "y": "a.u."}},
                   "annotations": [], "layout": {}}]}
        mpp = os.path.join(tmp, "mp_spec.json")
        write_json(mpp, mp)
        r = run("validate_spec.py",
                ["--spec", mpp, "--corpus", corpus_dir,
                 "--report", os.path.join(check_dir, "v_mp.json")])
        expect("validate multi-panel", r.returncode, 0, None,
               r.stderr or "")
        mpdir = os.path.join(tmp, "out_mp")
        r = run("render_figure.py",
                ["--spec", mpp, "--outdir", mpdir,
                 "--report", os.path.join(check_dir, "r_mp.json")])
        expect("render multi-panel", r.returncode, 0, None,
               r.stderr or "")
        if r.returncode == 0:
            svg = open(os.path.join(mpdir, "figure.svg"),
                       encoding="utf-8").read()
            ok = "panels/a/" in svg and "panels/b/" in svg and \
                "<text" in svg
            eprint("[%s] multi-panel svg layers+labels"
                   % ("OK " if ok else "FAIL"))
            if not ok:
                failures.append(("multi-panel svg", 0, ""))
        r = run("export_check.py",
                ["--spec", mpp, "--figdir", mpdir,
                 "--corpus", corpus_dir,
                 "--report", os.path.join(check_dir, "e_mp.json")])
        expect("export_check multi-panel", r.returncode, 0, None,
               r.stderr or "")

        # feedback loop: ranks must stay bounded and all entities render
        loop = copy.deepcopy(good_spec(corpus_dir, data_csv))
        loop["relations"].append(
            {"id": "r6", "type": "inhibits", "from": "e4", "to": "e1",
             "source": {"file": "materials.txt",
                        "quote": "ProteinC inhibits FactorB"}})
        lp = os.path.join(tmp, "loop_spec.json")
        write_json(lp, loop)
        lpdir = os.path.join(tmp, "out_loop")
        r = run("render_figure.py",
                ["--spec", lp, "--outdir", lpdir,
                 "--report", os.path.join(check_dir, "r_loop.json")])
        ok = r.returncode == 0
        if ok:
            svg = open(os.path.join(lpdir, "figure.svg"),
                       encoding="utf-8").read()
            ok = all(("entities/%s" % e) in svg
                     for e in ("e1", "e2", "e3", "e4", "e5", "e6"))
        eprint("[%s] feedback-loop render (ranks bounded, all nodes drawn)"
               % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("feedback loop render", r.returncode,
                             r.stderr[:300]))

        # nested groups render
        nest = copy.deepcopy(good_spec(corpus_dir, data_csv))
        nest["groups"] = [
            {"id": "gcell", "label": "Cell", "members": [],
             "source": {"file": "materials.txt",
                        "quote": "in the cytoplasm"}},
            {"id": "g1", "label": "Cytoplasm", "parent": "gcell",
             "members": ["e3", "e4"],
             "source": {"file": "materials.txt",
                        "quote": "in the cytoplasm"}}]
        np_ = os.path.join(tmp, "nest_spec.json")
        write_json(np_, nest)
        r = run("render_figure.py",
                ["--spec", np_, "--outdir", os.path.join(tmp, "out_nest"),
                 "--report", os.path.join(check_dir, "r_nest.json")])
        expect("render nested groups", r.returncode, 0, None,
               r.stderr or "")

        # spanning edge must be bypass-routed around the middle node:
        # audit must report zero "passes through" warnings
        span = copy.deepcopy(good_spec(corpus_dir, data_csv))
        span["relations"] = [
            {"id": "r1", "type": "activates", "from": "e1", "to": "e2",
             "source": {"file": "materials.txt",
                        "quote": "LigandE activates ReceptorF"}},
            {"id": "r2", "type": "activates", "from": "e2", "to": "e3",
             "source": {"file": "materials.txt",
                        "quote": "ReceptorF activates KinaseA"}},
            {"id": "r3", "type": "phosphorylates", "from": "e3", "to": "e4",
             "source": {"file": "materials.txt",
                        "quote": "KinaseA phosphorylates FactorB"}},
            {"id": "r4", "type": "inhibits", "from": "e5", "to": "e4",
             "label": "X",
             "source": {"file": "materials.txt",
                        "quote": "ProteinC inhibits FactorB"}},
            {"id": "r5", "type": "binds", "from": "e6", "to": "e4",
             "source": {"file": "materials.txt",
                        "quote": "ComplexD binds FactorB"}}]
        span["layout"] = {}
        sp2 = os.path.join(tmp, "span_spec.json")
        write_json(sp2, span)
        r = run("render_figure.py",
                ["--spec", sp2, "--outdir", os.path.join(tmp, "out_span"),
                 "--report", os.path.join(check_dir, "r_span.json")])
        ok = r.returncode == 0 and "passes through entity" not in r.stderr
        eprint("[%s] spanning-edge bypass (no node crossings)"
               % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("spanning bypass", r.returncode,
                             r.stderr[:300]))

        # chart without xlabel warns (axis labels are scored elements)
        nx = chart_spec(data_csv)
        del nx["chart"]["xlabel"]
        nxp = os.path.join(tmp, "no_xlabel.json")
        write_json(nxp, nx)
        r = run("validate_spec.py", ["--spec", nxp, "--corpus", corpus_dir,
                                     "--report",
                                     os.path.join(check_dir,
                                                  "v_noxlabel.json")])
        ok = r.returncode == 0 and "no xlabel" in r.stderr
        eprint("[%s] chart missing xlabel warns" % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("xlabel warning", r.returncode,
                             r.stderr[:300]))

        # relations drawn but glyphs legend disabled warns
        ng = copy.deepcopy(good_spec(corpus_dir, data_csv))
        ng["legend"]["show_relation_glyphs"] = False
        ngp = os.path.join(tmp, "no_glyphs.json")
        write_json(ngp, ng)
        r = run("validate_spec.py", ["--spec", ngp, "--corpus", corpus_dir,
                                     "--report",
                                     os.path.join(check_dir,
                                                  "v_noglyphs.json")])
        ok = r.returncode == 0 and "show_relation_glyphs" in r.stderr
        eprint("[%s] disabled relation glyphs warns"
               % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("glyphs warning", r.returncode,
                             r.stderr[:300]))

        # chart key aliases accepted (x_label/y_label -> xlabel/ylabel)
        ac = chart_spec(data_csv)
        ac["chart"]["x_label"] = ac["chart"].pop("xlabel")
        ac["chart"]["y_label"] = ac["chart"].pop("ylabel")
        ap = os.path.join(tmp, "alias_chart.json")
        write_json(ap, ac)
        r = run("validate_spec.py", ["--spec", ap, "--corpus", corpus_dir,
                                     "--report",
                                     os.path.join(check_dir,
                                                  "v_alias.json")])
        ok = r.returncode == 0 and "alias of" in r.stderr
        eprint("[%s] chart key aliases accepted with warning"
               % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("chart aliases", r.returncode,
                             r.stderr[:300]))

        # narrow canvas: LR must flip to TB / widen, never off-canvas
        narrow = copy.deepcopy(good_spec(corpus_dir, data_csv))
        narrow["figure"]["preset"] = "journal_1col"
        narrow["figure"]["orientation"] = "LR"
        np2 = os.path.join(tmp, "narrow_spec.json")
        write_json(np2, narrow)
        r = run("render_figure.py",
                ["--spec", np2, "--outdir",
                 os.path.join(tmp, "out_narrow"),
                 "--report", os.path.join(check_dir, "r_narrow.json")])
        ok = r.returncode == 0 and "outside the canvas" not in r.stderr
        eprint("[%s] narrow canvas: no off-canvas entities"
               % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("narrow canvas", r.returncode,
                             r.stderr[:300]))

        # edit path: --list inventories addressable elements
        r = run("edit_svg.py",
                ["--svg", os.path.join(tmp, "out_schematic",
                                       "figure.svg"), "--list"])
        expect("edit_svg --list inventory", r.returncode, 0,
               "entities/e1", r.stderr or "")

        # edit path: rename a label, verify preservation accounting
        ops = [{"op": "set_text",
                "target": {"text": "FactorB"}, "value": "FactorB*",
                "reason": "selfcheck rename"}]
        ops_p = os.path.join(tmp, "ops.json")
        write_json(ops_p, ops)
        edited = os.path.join(tmp, "edited.svg")
        r = run("edit_svg.py",
                ["--svg", os.path.join(figdir, "figure.svg"),
                 "--ops", ops_p, "--out", edited,
                 "--report", os.path.join(check_dir, "edit.json")])
        rep = read_json(os.path.join(check_dir, "edit.json"), default={})
        ok = r.returncode == 0 and rep.get("elements_changed", 0) >= 1 \
            and rep.get("elements_preserved_verified", 0) > 0
        eprint("[%s] edit_svg rename + preservation accounting"
               % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("edit_svg", r.returncode, r.stderr[:400]))
        # edited SVG must keep the XML declaration and provenance comment
        etext = open(edited, encoding="utf-8").read() \
            if os.path.isfile(edited) else ""
        ok = etext.lstrip().startswith("<?xml") and \
            "provenance: generator=render_figure.py" in etext
        eprint("[%s] edit_svg declaration+comment preserved"
               % ("OK " if ok else "FAIL"))
        if not ok:
            failures.append(("edit_svg preservation", 0, ""))
        # export_check must accept explicit paths (edited artifacts)
        r = run("export_check.py",
                ["--svg", edited, "--figdir", tmp,
                 "--report", os.path.join(check_dir, "e_edited.json")])
        epass = r.returncode == 0 or "PNG export missing" in r.stderr
        eprint("[%s] export_check on edited svg (explicit paths)"
               % ("OK " if epass else "FAIL"))
        if not epass:
            failures.append(("export_check edited", r.returncode,
                             r.stderr[:300]))

    # run_case: one-command pipeline produces a formula result; the
    # auto-extracted first pass must be partial until reviewed, and
    # setting reviewed:true upgrades it to complete
    rc_dir = os.path.join(tmp, "runcase")
    os.makedirs(os.path.join(rc_dir, "input"), exist_ok=True)
    shutil.copyfile(os.path.join(corpus_dir, "materials.txt"),
                    os.path.join(rc_dir, "input", "materials.txt"))
    write_json(os.path.join(rc_dir, "input", "case.json"),
               {"case_id": "selfcheck-runcase",
                "output_contract": {"editable_source": "object",
                                    "export_artifact": "object",
                                    "content_map": "array",
                                    "compliance_checks": "object",
                                    "exceptions": "array"}})
    r = run("run_case.py",
            ["--case", os.path.join(rc_dir, "input", "case.json"),
             "--input", os.path.join(rc_dir, "input"),
             "--work", os.path.join(rc_dir, "work"),
             "--out", os.path.join(rc_dir, "output")])
    res = read_json(os.path.join(rc_dir, "output", "result.json"),
                    default={})
    cc = res.get("compliance_checks") or {}
    gain_cov = ((res.get("gain_evidence") or {}).get("skill") or {}) \
        .get("evidence_coverage", 0)
    ok = r.returncode == 0 \
        and res.get("status") == "partial" \
        and any("not yet reviewed" in e.lower()
                for e in (res.get("exceptions") or [])) \
        and len(res.get("content_map") or []) >= 5 \
        and cc.get("relation_checks", {}).get("gate") == "enforced" \
        and cc.get("export_checks", {}).get("gate") == "enforced" \
        and (res.get("export_artifact") or {}).get("svg") \
        and gain_cov > 0.5
    eprint("[%s] run_case pipeline: auto first pass = partial"
           % ("OK " if ok else "FAIL"))
    if not ok:
        failures.append(("run_case pipeline", r.returncode,
                         json.dumps(res, ensure_ascii=False)[:300]))
    # review upgrade: mark reviewed -> re-assemble -> complete
    spec_p2 = os.path.join(rc_dir, "work", "figure_spec.json")
    sp2 = read_json(spec_p2, default={})
    sp2.pop("auto_extracted", None)
    sp2["reviewed"] = True
    write_json(spec_p2, sp2)
    r = run("assemble_result.py",
            ["--case", os.path.join(rc_dir, "input", "case.json"),
             "--spec", spec_p2,
             "--figdir", os.path.join(rc_dir, "output", "figure"),
             "--outdir", os.path.join(rc_dir, "output"),
             "--corpus", os.path.join(rc_dir, "work", "parsed"),
             "--corpus", os.path.join(rc_dir, "input"),
             "--validate-report",
             os.path.join(rc_dir, "work", "check",
                          "validate_report.json"),
             "--render-report",
             os.path.join(rc_dir, "work", "check", "render_report.json"),
             "--export-report",
             os.path.join(rc_dir, "work", "check", "export_report.json")])
    res2b = read_json(os.path.join(rc_dir, "output", "result.json"),
                      default={})
    ok = r.returncode == 0 and res2b.get("status") == "complete"
    eprint("[%s] reviewed:true upgrades result to complete"
           % ("OK " if ok else "FAIL"))
    if not ok:
        failures.append(("reviewed upgrade", r.returncode,
                         json.dumps(res2b, ensure_ascii=False)[:300]))

    # edit case: edit_requests in case.json -> automatic ops + edit_record
    ed_dir = os.path.join(tmp, "runcase_edit")
    os.makedirs(os.path.join(ed_dir, "input"), exist_ok=True)
    shutil.copyfile(os.path.join(tmp, "out_schematic", "figure.svg"),
                    os.path.join(ed_dir, "input", "figure.svg"))
    write_json(os.path.join(ed_dir, "input", "case.json"),
               {"case_id": "selfcheck-edit",
                "output_contract": {"edited_source": "file",
                                    "compliance_checks": "object",
                                    "exceptions": "array"},
                "edit_requests": [
                    {"op": "set_text", "old": "KinaseA",
                     "new": "KinaseA*", "reason": "rename per task"}]})
    r = run("run_case.py",
            ["--case", os.path.join(ed_dir, "input", "case.json"),
             "--input", os.path.join(ed_dir, "input"),
             "--work", os.path.join(ed_dir, "work"),
             "--out", os.path.join(ed_dir, "output")])
    res3 = read_json(os.path.join(ed_dir, "output", "result.json"),
                     default={})
    er = (res3.get("compliance_checks") or {}).get("edit_record") or {}
    ok = r.returncode == 0 \
        and os.path.isfile(os.path.join(ed_dir, "output", "figure",
                                        "figure_edited.svg")) \
        and er.get("gate") == "enforced" \
        and er.get("elements_changed", 0) >= 1
    eprint("[%s] run_case edit auto-ops -> edit_record enforced"
           % ("OK " if ok else "FAIL"))
    if not ok:
        failures.append(("edit auto-ops", r.returncode,
                         json.dumps(res3, ensure_ascii=False)[:300]))

    # chart skeleton: data-only input -> functional chart in one command
    ch_dir = os.path.join(tmp, "runcase_chart")
    os.makedirs(os.path.join(ch_dir, "input"), exist_ok=True)
    shutil.copyfile(data_csv, os.path.join(ch_dir, "input", "data.csv"))
    write_json(os.path.join(ch_dir, "input", "case.json"),
               {"case_id": "selfcheck-chart",
                "output_contract": {"editable_source": "object",
                                    "export_artifact": "object",
                                    "exceptions": "array"}})
    r = run("run_case.py",
            ["--case", os.path.join(ch_dir, "input", "case.json"),
             "--input", os.path.join(ch_dir, "input"),
             "--work", os.path.join(ch_dir, "work"),
             "--out", os.path.join(ch_dir, "output")])
    csp = read_json(os.path.join(ch_dir, "work", "figure_spec.json"),
                    default={})
    ok = r.returncode == 0 \
        and (csp.get("chart") or {}).get("x") \
        and (csp.get("chart") or {}).get("y") \
        and os.path.isfile(os.path.join(ch_dir, "output", "figure",
                                        "figure.png"))
    eprint("[%s] run_case chart skeleton renders (auto x/y)"
           % ("OK " if ok else "FAIL"))
    if not ok:
        failures.append(("chart skeleton", r.returncode,
                         json.dumps(csp, ensure_ascii=False)[:300]))

    # build_result: missing contract field -> null + uncertainty;
    # evidence without verbatim quote must be flagged
    case_p2 = os.path.join(tmp, "case2.json")
    write_json(case_p2, {"case_id": "selfcheck-001",
                         "task": "draw",
                         "output_contract": {"editable_source": "file",
                                             "exports": "files"}})
    ans = {"status": "partial",
           "result": {"editable_source": "figure/figure.svg"},
           "evidence": [{"claim": "X activates Y",
                         "source_file": "materials.txt"}]}
    ans_p = os.path.join(tmp, "answers_sc.json")
    write_json(ans_p, ans)
    outd2 = os.path.join(tmp, "out_build")
    r = run("build_result.py", ["--case", case_p2, "--answers", ans_p,
                                "--outdir", outd2])
    res2 = read_json(os.path.join(outd2, "result.json"), default={})
    ok = r.returncode == 0 \
        and res2.get("case_id") == "selfcheck-001" \
        and res2.get("result", {}).get("exports") is None \
        and any("without verbatim quote" in u
                for u in (res2.get("uncertainties") or [])) \
        and any("not provided" in u
                for u in (res2.get("uncertainties") or [])) \
        and "复核指南" in (res2.get("notes") or "")
    eprint("[%s] build_result contract+quote+review-guide checks"
           % ("OK " if ok else "FAIL"))
    if not ok:
        failures.append(("build_result", r.returncode, r.stderr[:300]))

    eprint("=" * 60)
    if failures:
        eprint("SELFCHECK FAILED: %d case(s)" % len(failures))
        for name, rc, err in failures:
            eprint("  - %s (rc=%s): %s" % (name, rc, err))
        return 1
    eprint("SELFCHECK PASSED (all fixtures synthetic)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
