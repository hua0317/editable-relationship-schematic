#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 2 - render figure_spec.json into an editable, layered figure.

Single engine (matplotlib) so SVG / PDF / PNG are the SAME figure:

* SVG  - svg.fonttype='none'  -> text stays real <text> (selectable,
         retypable); every artist carries a hierarchical gid
         ("entities/e1", "relations/r1", "panels/b/data/series_drug",
         "legend", ...) which becomes named <g> layers in
         Inkscape/Illustrator;
* PDF  - pdf.fonttype=42      -> TrueType fonts embedded (journal-safe);
* PNG  - preset DPI (>=300)   -> raster preview / submission copy.

The figure_spec.json itself is copied next to the exports: it is the
master editable source. Change the spec (or the bound data file) and
re-run this script - the figure, legend and data mapping update together.
That is the data-driven redraw path the rubric asks for.

Supports multi-panel figures (spec.panels[], each panel a schematic or a
chart with its own panel_label, arranged on a grid), error-bar columns
and multi-column y series in charts, and self-loop relations.

Layout for schematics: layered (ranked) placement, ranks from
spec.layout.ranks or longest-path over directed relations; barycentre
passes order nodes within ranks to reduce edge crossings; groups are
containment boxes drawn behind their members; edges that would cross an
unrelated node are bent away with an arc; glyphs follow
templates/visual_grammar.md (activates->arrow, inhibits->T-bar,
binds->plain line, dashed=indirect/putative).

Output is deterministic (no timestamps) given the same spec + data.

Usage:
  python render_figure.py --spec /app/work/figure_spec.json \
      --outdir /app/output/figure --report /app/work/check/render_report.json
"""
import json
import math
import os
import shutil
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (eprint, read_json, read_text, sha1_text, write_json,
                    write_text)
from validate_spec import find_data_file, normalize_chart, read_table

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MM_PER_PT = 25.4 / 72.0

GLYPH_LABEL = {"activates": "activates", "promotes": "activates",
               "induces": "activates", "increases": "increases",
               "enhances": "increases", "raises": "increases",
               "decreases": "decreases", "reduces": "decreases",
               "lowers": "decreases", "precedes": "precedes",
               "produces": "produces", "expresses": "expresses",
               "phosphorylates": "phosphorylates", "modifies": "modifies",
               "translocates": "translocates", "degrades": "degrades",
               "inhibits": "inhibits", "represses": "inhibits",
               "blocks": "inhibits", "binds": "binds",
               "associates": "binds", "complexes": "binds",
               "correlates": "binds", "regulates": "regulates"}
ARROW_TYPES = ("activates", "promotes", "induces", "increases", "enhances",
               "raises", "precedes", "produces", "expresses",
               "phosphorylates", "modifies", "translocates", "degrades",
               "regulates")
TBAR_TYPES = ("inhibits", "represses", "blocks", "decreases", "reduces",
              "lowers")
LINE_TYPES = ("binds", "associates", "complexes", "correlates")

CJK_CANDIDATES = ["Noto Sans CJK SC", "Noto Sans CJK JP",
                  "Source Han Sans SC", "Source Han Sans CN",
                  "WenQuanYi Zen Hei", "WenQuanYi Micro Hei",
                  "SimHei", "Microsoft YaHei", "PingFang SC"]


def load_presets():
    p = os.path.join(SKILL_DIR, "templates", "export_presets.json")
    return read_json(p, default={}) or {}


def load_palettes():
    p = os.path.join(SKILL_DIR, "templates", "palettes.json")
    d = read_json(p, default={}) or {}
    return d.get("palettes") or {}


def resolve_font(family, warnings, needs_cjk=False):
    """Return (sans_serif_list, actual_desc). Builds a real fallback list
    so CJK labels do not render as tofu when the primary font lacks the
    glyphs; every fallback actually installed is recorded."""
    try:
        from matplotlib import font_manager
        installed = {f.name for f in font_manager.fontManager.ttflist}
        f = font_manager.findfont(font_manager.FontProperties(
            family=family), fallback_to_default=True)
        actual = os.path.splitext(os.path.basename(f))[0]
        chain = []
        if family in installed:
            chain.append(family)
        else:
            warnings.append("font '%s' not installed; fell back to '%s' "
                            "(recorded, not silently assumed)"
                            % (family, actual))
        if needs_cjk:
            cjk_hit = None
            for cand in CJK_CANDIDATES:
                if cand in installed:
                    cjk_hit = cand
                    if cand not in chain:
                        chain.append(cand)
                    break
            if cjk_hit is None:
                warnings.append("spec contains CJK text but no CJK font "
                                "found (tried %s); glyphs may render as "
                                "tofu - recorded, install a CJK font to "
                                "fix" % ", ".join(CJK_CANDIDATES[:4]))
        if "DejaVu Sans" not in chain:
            chain.append("DejaVu Sans")
        return chain, ", ".join(chain)
    except Exception:
        return [family], family


def spec_needs_cjk(spec):
    import re
    txt = json.dumps(spec, ensure_ascii=False)
    return bool(re.search(r"[一-鿿぀-ヿ가-힯]", txt))


def wrap_label(label, width_chars):
    out = []
    for part in str(label).split("\n"):
        out.extend(textwrap.wrap(part, width_chars) or [""])
    return "\n".join(out)


def extend_palette(palette, n):
    """Guarantee n visually distinct colors: beyond the curated palette,
    generate evenly HSV-spaced muted colors (deterministic)."""
    if n <= len(palette):
        return palette
    import colorsys
    out = list(palette)
    extra = n - len(palette)
    for i in range(extra):
        h = (i + 0.5) / extra
        r, g, b = colorsys.hsv_to_rgb(h, 0.55, 0.78)
        out.append("#%02X%02X%02X" % (int(r * 255), int(g * 255),
                                      int(b * 255)))
    return out


def default_preset():
    return {"width_mm": 183, "max_height_mm": 247,
            "font_family": "DejaVu Sans", "font_pt": 7,
            "min_font_pt": 5, "line_pt": 1.0, "dpi": 600,
            "palette": "okabe_ito"}


def resolve_preset(spec, presets, warnings):
    preset_name = (spec.get("figure") or {}).get("preset", "journal_2col")
    preset = dict((presets.get("presets") or {}).get(preset_name) or {})
    if not preset:
        warnings.append("unknown preset '%s'; using built-in defaults"
                        % preset_name)
        preset = default_preset()
    return preset


# ------------------------------------------------------- schematic layout
def compute_ranks(spec, warnings):
    """Layered ranks via longest path. Feedback loops are handled by
    removing DFS back edges first (an unbounded relaxation would push
    nodes off-canvas - that bug class is guarded by a rank cap too)."""
    entities = [e["id"] for e in spec.get("entities") or [] if e.get("id")]
    directed = [(r["from"], r["to"]) for r in spec.get("relations") or []
                if r.get("type") in ARROW_TYPES + TBAR_TYPES
                and r.get("from") in entities and r.get("to") in entities
                and r.get("from") != r.get("to")]
    override = (spec.get("layout") or {}).get("ranks") or {}
    n = len(entities)

    succ = {}
    for a, b in directed:
        succ.setdefault(a, []).append(b)

    # DFS cycle detection: edges into a gray (on-stack) node are back
    # edges and are ignored for ranking (they still render as edges)
    color = {e: 0 for e in entities}   # 0 white, 1 gray, 2 black
    back_edges = set()

    def dfs(u, stack):
        color[u] = 1
        for v in succ.get(u, []):
            if color.get(v, 2) == 1:
                back_edges.add((u, v))
            elif color.get(v) == 0:
                dfs(v, stack + [u])
        color[u] = 2

    for e in entities:
        if color[e] == 0:
            dfs(e, [])
    if back_edges:
        warnings.append("feedback loop(s) detected; %d back edge(s) "
                        "ignored for layering (still drawn): %s - verify "
                        "loop rendering, fix with layout.ranks if needed"
                        % (len(back_edges), sorted(back_edges)))

    dag = [(a, b) for a, b in directed if (a, b) not in back_edges]
    succ_dag = {}
    for a, b in dag:
        succ_dag.setdefault(a, []).append(b)
    ranks = {e: 0 for e in entities}
    changed = True
    guard = 0
    while changed and guard <= n + 1:
        changed = False
        guard += 1
        for a, bs in succ_dag.items():
            for b in bs:
                if ranks[b] < ranks[a] + 1:
                    ranks[b] = min(ranks[a] + 1, max(0, n - 1))
                    changed = True
    for e, r in override.items():
        if e in ranks:
            ranks[e] = r
        else:
            warnings.append("layout.ranks references unknown entity '%s'"
                            % e)
    return ranks


def node_geometry(spec, font_pt, warnings, max_w_cap=48.0):
    geom = {}
    for e in spec.get("entities") or []:
        eid = e.get("id")
        if not eid:
            continue
        label = wrap_label(e.get("label", eid), 16)
        lines = label.split("\n")
        maxchars = max(len(x) for x in lines)
        w = max(16.0, min(max_w_cap,
                          4.0 + maxchars * font_pt * MM_PER_PT * 0.62))
        h = 5.0 + len(lines) * font_pt * MM_PER_PT * 1.25
        geom[eid] = {"label": label, "w": w, "h": h}
    return geom


def fit_node_width(spec, ranks, font_pt, width_mm, orient, warnings):
    """Adaptive node width. A rank boundary crossed by k edges needs one
    connector lane per edge; when the canvas is too narrow for full-width
    nodes PLUS those lanes, shrink the nodes (labels wrap to more lines)
    instead of letting parallel connectors fuse into a solid bar."""
    dummy = []
    geom = node_geometry(spec, font_pt, dummy)
    ents = list(geom)
    if orient != "LR" or len(ents) < 2:
        return geom
    n_ranks = max(ranks.get(e, 0) for e in ents) + 1
    if n_ranks < 2:
        return geom
    xing = {}
    for rel in spec.get("relations") or []:
        ra_, rb_ = ranks.get(rel.get("from")), ranks.get(rel.get("to"))
        if ra_ is None or rb_ is None or ra_ == rb_:
            continue
        for k in range(min(ra_, rb_), max(ra_, rb_)):
            xing[k] = xing.get(k, 0) + 1
    busiest = max(xing.values()) if xing else 0
    h_gap_req = 14.0
    if busiest > 1:
        h_gap_req = max(14.0, min(30.0, 1.9 * busiest + 5.0))
    usable_w = width_mm - 20.0
    trial = geom
    for cap in (48.0, 44.0, 40.0, 36.0, 30.0):
        trial = node_geometry(spec, font_pt, dummy, max_w_cap=cap)
        max_w = max(t["w"] for t in trial.values())
        need = n_ranks * max_w + (n_ranks - 1) * h_gap_req
        if need <= usable_w:
            if cap < 48.0:
                warnings.append(
                    "node width capped at %.0fmm (labels wrapped tighter) "
                    "to keep %d connector lane(s) per rank boundary "
                    "readable; consider fewer ranks or a wider preset"
                    % (cap, busiest))
            break
    return trial


def entity_bands(spec, ents):
    """Group entities into horizontal (LR) / vertical (TB) bands.

    A containment group must enclose *only* its members: drawing a box as the
    bounding box of members is enough for correctness only when no other node
    happens to fall inside that rectangle.  With a plain rank grid, drivers in
    rank 0 sit between a group's rank-0 member and its rank-2 member, so the
    box swallows them - the figure then reads as if the drivers were part of
    that compartment (a structural error, not a cosmetic one).  Reserving one
    band per top-level group and keeping ungrouped nodes in their own band
    makes the containment exclusive by construction.

    Returns a list of dicts {"key","group","members"} in cross-axis order.
    """
    groups = spec.get("groups") or []
    g_by_id = {g.get("id"): g for g in groups if g.get("id")}

    def gdepth(gid, seen=()):
        g = g_by_id.get(gid)
        d = 0
        while g and g.get("parent") in g_by_id and g.get("id") not in seen:
            seen = seen + (g.get("id"),)
            g = g_by_id.get(g.get("parent"))
            d += 1
        return d

    # innermost membership wins, so nested compartments stay intact
    inner = {}
    for g in groups:
        gid = g.get("id")
        if not gid:
            continue
        d = gdepth(gid)
        for m in g.get("members") or []:
            if m not in ents:
                continue
            if m not in inner or d > inner[m][0]:
                inner[m] = (d, gid)

    def top_of(gid):
        seen = ()
        g = g_by_id.get(gid)
        while g and g.get("parent") in g_by_id and g.get("id") not in seen:
            seen = seen + (g.get("id"),)
            g = g_by_id[g.get("parent")]
        return g.get("id") if g else None

    bands = {}
    order = []
    for eid in ents:
        if eid in inner:
            key = "g:" + str(top_of(inner[eid][1]))
        else:
            key = "_free"
        if key not in bands:
            bands[key] = {"key": key,
                          "group": None if key == "_free" else key[2:],
                          "members": []}
            order.append(key)
        bands[key]["members"].append(eid)
    return [bands[k] for k in order]


def place_nodes(spec, geom, ranks, width_mm, orient, foot_h,
                legend_h, warnings=None):
    """Band-aware layered placement.

    Flow axis = rank (left->right for LR, top->bottom for TB); cross axis is
    reserved per band so containment boxes are exclusive.  Within a band the
    nodes of one rank are stacked and re-ordered by neighbour barycentre to
    cut crossings, which keeps the figure readable at print size.
    """
    ents = [e.get("id") for e in spec.get("entities") or []
            if e.get("id") in geom]
    if not ents:
        return {}, 12.0 + foot_h + legend_h + 8.0, "LR", width_mm
    margin, top, v_gap, h_gap = 10.0, 12.0, 6.0, 14.0
    by_rank = {}
    for eid in ents:
        by_rank.setdefault(ranks.get(eid, 0), []).append(eid)
    max_rank = max(by_rank)
    n_ranks = max_rank + 1
    max_w = max(geom[e]["w"] for e in ents)
    max_h = max(geom[e]["h"] for e in ents)
    usable_w = width_mm - 2 * margin
    # a channel carries every edge that spans that rank boundary; give it
    # room for one leg per edge, otherwise parallel connectors fuse into a
    # solid bar and the reader cannot follow any single one of them
    xing = {}
    for rel in spec.get("relations") or []:
        ra_, rb_ = ranks.get(rel.get("from")), ranks.get(rel.get("to"))
        if ra_ is None or rb_ is None or ra_ == rb_:
            continue
        for k in range(min(ra_, rb_), max(ra_, rb_)):
            xing[k] = xing.get(k, 0) + 1
    busiest = max(xing.values()) if xing else 0
    if busiest > 1:
        h_gap = max(h_gap, min(30.0, 1.9 * busiest + 5.0))
    if n_ranks > 1:
        need = n_ranks * max_w + (n_ranks - 1) * h_gap
        if need > usable_w:
            h_gap = max(6.0, (usable_w - n_ranks * max_w) / (n_ranks - 1))
    if orient == "LR" and n_ranks > 1 and \
            n_ranks * max_w + (n_ranks - 1) * 6.0 > usable_w:
        # even at the minimum channel gap the ranks cannot fit the width:
        # boxes would land OFF the canvas (the worst outcome - invisible
        # nodes).  A tall top-to-bottom flow always fits the width, so
        # flip orientation and warn; exceeding max_height is the lesser
        # evil and is reported separately.
        if warnings is not None:
            warnings.append(
                "orientation LR cannot fit %d ranks in %.0f mm width; "
                "rendered top-to-bottom instead (all entities stay on "
                "canvas; use a wider preset or split panels to force LR)"
                % (n_ranks, width_mm))
        orient = "TB"
    flow_size = (lambda e: geom[e]["w"]) if orient == "LR" \
        else (lambda e: geom[e]["h"])
    cross_size = (lambda e: geom[e]["h"]) if orient == "LR" \
        else (lambda e: geom[e]["w"])

    bands = entity_bands(spec, ents)

    neigh = {e: [] for e in ents}
    for rel in spec.get("relations") or []:
        a, b = rel.get("from"), rel.get("to")
        if a in neigh and b in neigh and a != b:
            neigh[a].append(b)
            neigh[b].append(a)

    # order bands along the cross axis by the flow position of their members:
    # upstream compartments sit first, so the reading order follows the flow
    def band_key(b):
        rs = [ranks.get(e, 0) for e in b["members"]]
        return (min(rs), sum(rs) / len(rs), b["group"] or "~free")
    bands.sort(key=band_key)

    def stack_bands(vg):
        """One pass of per-band stacking at a given intra-band gap."""
        cpos, total, sbox, ngap = {}, 0.0, 0.0, 0
        band_geo = []
        for b in bands:
            groups_r = {}
            for e in b["members"]:
                groups_r.setdefault(ranks.get(e, 0), []).append(e)
            for _ in range(3):
                for r in sorted(groups_r):
                    ms = groups_r[r]
                    if len(ms) < 2:
                        continue
                    keyed = []
                    for m in ms:
                        ns = [cpos[n] for n in neigh.get(m, [])
                              if n in cpos]
                        keyed.append((sum(ns) / len(ns) if ns else 0.0, m))
                    keyed.sort()
                    groups_r[r] = [m for _k, m in keyed]
            band_cross = 0.0
            for r, ms in groups_r.items():
                band_cross = max(band_cross,
                                 sum(cross_size(m) for m in ms)
                                 + vg * (len(ms) - 1))
            pad = 13.0 if b["group"] else 4.0
            band_cross += pad
            base = total + pad / 2.0
            for r, ms in groups_r.items():
                hh = sum(cross_size(m) for m in ms) + vg * (len(ms) - 1)
                c = base + (band_cross - pad - hh) / 2.0
                for m in ms:
                    cpos[m] = c + cross_size(m) / 2.0
                    sbox += cross_size(m)
                    c += cross_size(m) + vg
                ngap += max(0, len(ms) - 1)
            band_geo.append((b, total, band_cross, pad))
            total += band_cross
        return cpos, total, sbox, ngap, band_geo

    cross_pos, total_cross, box_sum, n_gaps, band_geo = stack_bands(v_gap)
    if orient != "LR" and total_cross > usable_w:
        # the cross axis is the canvas width in TB mode: shrink only the
        # gaps (never the boxes, never a linear rescale - that is what made
        # neighbours collide)
        if n_gaps:
            vg2 = max(1.2, (usable_w - box_sum) / float(n_gaps))
            cross_pos, total_cross, box_sum, n_gaps, band_geo = \
                stack_bands(vg2)
    width_used = width_mm
    if orient != "LR" and total_cross > usable_w * 1.02:
        # even gap-shrunk TB packing exceeds the preset width.  Falling
        # back to LR would push boxes off the canvas (invisible nodes =
        # failed figure); widening the canvas keeps every entity visible
        # and reviewable - the width violation is reported honestly.
        cross_pos, total_cross, box_sum, n_gaps, band_geo = \
            stack_bands(v_gap)
        width_used = 2 * margin + total_cross
        usable_w = width_used - 2 * margin
        if warnings is not None:
            warnings.append(
                "canvas widened to %.0f mm (preset %.0f mm) to keep all "
                "%d entities on canvas; choose a wider preset or split "
                "panels for journal-width compliance"
                % (width_used, width_mm, len(ents)))
    pos = {}
    if orient == "LR":
        body_h = max(total_cross, max_h)
        for r, ms in by_rank.items():
            x = margin + max_w / 2 + r * (max_w + h_gap) \
                + (usable_w - (n_ranks * max_w
                               + (n_ranks - 1) * h_gap)) / 2
            for m in ms:
                pos[m] = (x, top + cross_pos[m])
        height = top + body_h + foot_h + legend_h + 8.0
    else:
        shift = margin + max(0.0, (usable_w - total_cross) / 2.0)
        for r, ms in by_rank.items():
            y = top + max_h / 2 + r * (max_h + h_gap)
            for m in ms:
                pos[m] = (shift + cross_pos[m], y)
        height = top + n_ranks * (max_h + h_gap) + foot_h + legend_h + 8.0
    return pos, height, orient, width_used



def orth_route(pos, geom, a, b, orient, pa, pb):
    """Right-angle connector that runs its long leg inside the channel
    between two rank columns.

    Straight leader lines between columns clip the labels of whatever sits
    between them - in a block diagram that reads as if an edge touched an
    unrelated entity, which is a correctness problem, not just an aesthetic
    one.  A Manhattan route keeps the vertical run in the empty channel, so
    an edge only ever meets the two boxes it connects.  Returns None for
    back-edges and too-narrow gaps, where the caller falls back to an arc.
    """
    if a not in pos or b not in pos or a == b or a not in geom or b not in geom:
        return None
    ca, cb = pos[a], pos[b]
    if orient == "LR":
        xa = ca[0] + geom[a]["w"] / 2.0
        xb = cb[0] - geom[b]["w"] / 2.0
        if xb - xa < 3.0:
            return None
        xc = (xa + xb) / 2.0
        lo_a, hi_a = ca[1] - geom[a]["h"] / 2.0 + 1.2, \
            ca[1] + geom[a]["h"] / 2.0 - 1.2
        lo_b, hi_b = cb[1] - geom[b]["h"] / 2.0 + 1.2, \
            cb[1] + geom[b]["h"] / 2.0 - 1.2
        ya = min(max(pa[1], lo_a), hi_a)
        yb = min(max(pb[1], lo_b), hi_b)
        return [(xa, ya), (xc, ya), (xc, yb), (xb, yb)]
    ya = ca[1] + geom[a]["h"] / 2.0
    yb = cb[1] - geom[b]["h"] / 2.0
    if yb - ya < 3.0:
        return None
    yc = (ya + yb) / 2.0
    lo_a, hi_a = ca[0] - geom[a]["w"] / 2.0 + 1.2, \
        ca[0] + geom[a]["w"] / 2.0 - 1.2
    lo_b, hi_b = cb[0] - geom[b]["w"] / 2.0 + 1.2, \
        cb[0] + geom[b]["w"] / 2.0 - 1.2
    xa_ = min(max(pa[0], lo_a), hi_a)
    xb_ = min(max(pb[0], lo_b), hi_b)
    return [(xa_, ya), (xa_, yc), (xb_, yc), (xb_, yb)]


def route_crosses(route, skip, geom, pos):
    """First entity (other than skip) whose box the polyline cuts."""
    for eid in pos:
        if eid in skip:
            continue
        r = _rect_of(eid, geom, pos)
        if any(_seg_hits_rect(route[k], route[k + 1], r)
               for k in range(len(route) - 1)):
            return eid
    return None


def bypass_route(a, b, pa, pb, pos, geom, margin_lim, orient="LR"):
    """Margin Manhattan bypass for an edge whose channel route would cut
    through intermediate entities. LR: vertical runs stay in the empty
    boundary channels, the long horizontal run goes through the node-free
    margin above/below the drawing. TB: mirrored (margin left/right)."""
    if a not in pos or b not in pos:
        return None
    ca, cb = pos[a], pos[b]
    flo = 0 if orient == "LR" else 1     # flow axis index
    crs = 1 - flo
    if cb[flo] <= ca[flo]:
        return None   # back-edge: caller falls back to an arc
    lanes = {}
    for eid, c in pos.items():
        lanes.setdefault(round(c[flo], 1), []).append(eid)
    xs = sorted(lanes)
    la, lb = round(ca[flo], 1), round(cb[flo], 1)
    i1, i2 = xs.index(la), xs.index(lb)
    if i2 <= i1:
        return None

    def ext(e, sign):   # flow-axis extent of a node box
        g = geom[e]
        half = (g["w"] if orient == "LR" else g["h"]) / 2.0
        return pos[e][flo] + sign * half

    def cext(e, sign):  # cross-axis extent
        g = geom[e]
        half = (g["h"] if orient == "LR" else g["w"]) / 2.0
        return pos[e][crs] + sign * half

    f1 = max(ext(e, +1) for e in lanes[la]) + 2.5
    f2 = min(ext(e, -1) for e in lanes[lb]) - 2.5
    if i1 + 1 < len(xs):
        nxt = min(ext(e, -1) for e in lanes[xs[i1 + 1]])
        if f1 > nxt - 1.0:
            f1 = (max(ext(e, +1) for e in lanes[la]) + nxt) / 2.0
    if i2 - 1 >= 0:
        prv = max(ext(e, +1) for e in lanes[xs[i2 - 1]])
        if f2 < prv + 1.0:
            f2 = (min(ext(e, -1) for e in lanes[lb]) + prv) / 2.0
    if f2 - f1 < 2.0:
        return None
    lo = min(cext(e, -1) for e in pos) - 3.5
    hi = max(cext(e, +1) for e in pos) + 3.5
    if lo >= margin_lim[0]:
        cbyp, side = lo, "near"
    elif hi <= margin_lim[1]:
        cbyp, side = hi, "far"
    else:
        return None
    if orient == "LR":
        xa, ya = pa
        xb, yb = pb
        return [(xa, ya), (f1, ya), (f1, cbyp), (f2, cbyp), (f2, yb),
                (xb, yb)], side
    xa, ya = pa
    xb, yb = pb
    return [(xa, ya), (xa, f1), (cbyp, f1), (cbyp, f2), (xb, f2),
            (xb, yb)], side


def compute_routes(spec, pos, geom, ends, orient, y_lim, warnings,
                   x_lim=None):
    """Final connector geometry for every relation: channel Manhattan
    route, upgraded to a margin bypass when it would cut an unrelated
    entity. Returns (routes, bypass_ids)."""
    routes, bypassed = {}, set()
    pend = []
    for idx, r in enumerate(spec.get("relations") or []):
        ra, rb = r.get("from"), r.get("to")
        if idx not in ends or ra == rb:
            continue
        rt = orth_route(pos, geom, ra, rb, orient, ends[idx][0],
                        ends[idx][1])
        if not rt:
            continue
        if route_crosses(rt, (ra, rb), geom, pos):
            pend.append(idx)
        else:
            routes[idx] = rt
    lanes = {}
    for idx in pend:
        r = (spec.get("relations") or [])[idx]
        ra, rb = r.get("from"), r.get("to")
        lim = y_lim if orient == "LR" else (x_lim or (3.0, 1e9))
        got = bypass_route(ra, rb, ends[idx][0], ends[idx][1], pos, geom,
                           lim, orient=orient)
        if not got:
            warnings.append(
                "layout: connector %s crosses an unrelated entity and no "
                "bypass margin is free; drawn as a curved arc - consider "
                "layout.ranks/positions" % (r.get("id") or ra))
            continue
        rt, side = got
        key = (round(rt[1][0] if orient == "LR" else rt[1][1]),
               round(rt[3][0] if orient == "LR" else rt[3][1]), side)
        k = lanes.get(key, 0)
        lanes[key] = k + 1
        if k:
            df = 1.4 * k                       # along flow-axis channels
            dc = (-2.4 * k) if side == "near" else (2.4 * k)
            pts = [list(p) for p in rt]
            if orient == "LR":
                pts[1][0] += df
                pts[2][0] += df
                pts[2][1] += dc
                pts[3][0] -= df
                pts[3][1] += dc
                pts[4][0] -= df
            else:
                pts[1][1] += df
                pts[2][1] += df
                pts[2][0] += dc
                pts[3][1] -= df
                pts[3][0] += dc
                pts[4][1] -= df
            rt = [tuple(p) for p in pts]
        routes[idx] = rt
        bypassed.add(idx)
    return routes, bypassed


def draw_polyline(ax, route, color, ls, line_pt, gid, Line2D):
    xs = [p[0] for p in route]
    ys = [p[1] for p in route]
    ax.add_line(Line2D(xs, ys, linewidth=line_pt, color=color, linestyle=ls,
                       solid_joinstyle="miter", solid_capstyle="butt",
                       zorder=3, gid=gid))


def poly_label_point(route, orient):
    """Label sits beside the long leg of the connector, inside the channel."""
    if orient == "LR":
        xc = route[1][0]
        ym = (route[1][1] + route[2][1]) / 2.0
        return xc + 1.4, ym
    # TB: anchor beside the entry leg, above the target box - the middle of
    # the horizontal corridor is crossed by the other verticals
    return route[3][0] + 1.6, route[3][1] - 1.2


def spread_endpoints(spec, pos, geom, border_point):
    """When several edges share a node, spread the attachment points
    along that node's border so arrowheads/T-bars do not overlap."""
    ends = {}
    per_node = {}
    for idx, r in enumerate(spec.get("relations") or []):
        a, b = r.get("from"), r.get("to")
        if a not in pos or b not in pos:
            continue
        if a == b:
            continue
        pa = border_point(a, pos[b])
        pb = border_point(b, pos[a])
        ends[idx] = [pa, pb]
        per_node.setdefault(a, []).append((idx, 0))
        per_node.setdefault(b, []).append((idx, 1))
    for node, lst in per_node.items():
        if len(lst) < 2:
            continue
        cx, cy = pos[node]
        pts = [(idx, side, ends[idx][side]) for idx, side in lst]
        lst_sorted = sorted(pts, key=lambda t: math.atan2(
            t[2][1] - cy, t[2][0] - cx))
        for i, (idx, side, pt) in enumerate(lst_sorted):
            close = [q for j, q in enumerate(lst_sorted) if j != i and
                     abs(q[2][0] - pt[0]) < 5.0 and
                     abs(q[2][1] - pt[1]) < 5.0]
            if not close:
                continue
            ang = math.atan2(pt[1] - cy, pt[0] - cx)
            tx, ty = -math.sin(ang), math.cos(ang)
            k = (i - (len(lst_sorted) - 1) / 2.0) * 3.2
            ends[idx][side] = (pt[0] + tx * k, pt[1] + ty * k)
    return ends


def arc_for_crossings(spec, pos, geom, ends, pad=1.5):
    """If an edge segment passes through a node box that is not its
    endpoint, return an arc radian per relation index bending AWAY from
    that box (deterministic)."""
    rads = {}
    rects = {}
    for eid, (cx, cy) in pos.items():
        g = geom[eid]
        rects[eid] = (cx - g["w"] / 2 - pad, cy - g["h"] / 2 - pad,
                      g["w"] + 2 * pad, g["h"] + 2 * pad)
    for idx, r in enumerate(spec.get("relations") or []):
        if idx not in ends:
            continue
        (x1, y1), (x2, y2) = ends[idx]
        for eid, (rx, ry, rw, rh) in rects.items():
            if eid in (r.get("from"), r.get("to")):
                continue
            hit = False
            for t in (i / 24.0 for i in range(1, 24)):
                px, py = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
                if rx <= px <= rx + rw and ry <= py <= ry + rh:
                    hit = True
                    break
            if hit:
                cx_b, cy_b = rx + rw / 2, ry + rh / 2
                cross = (x2 - x1) * (cy_b - y1) - (y2 - y1) * (cx_b - x1)
                rads[idx] = 0.22 if cross > 0 else -0.22
                break
    return rads


def legend_rows(glyph_labels, kind_names, width_mm):
    """Rows the legend strip actually needs, simulating the same
    wrap-after-draw rule the painter uses (an item that would run past
    width_mm-30 pushes the NEXT item onto a new row)."""
    widths = [10.0 + 3.2 * len(g) + 8.0 for g in glyph_labels] + \
             [6.5 + 3.2 * len(k) + 8.0 for k in kind_names]
    lx, rows = 10.0, 1
    for w in widths:
        lx += w
        if lx > width_mm - 30:
            rows += 1
            lx = 10.0
    return rows


def prepare_schematic(spec, preset, palettes, warnings):
    """Compute everything drawing needs (also used to measure height for
    multi-panel layout)."""
    font_req = preset.get("font_family", "DejaVu Sans")
    chain, actual_font = resolve_font(font_req, warnings,
                                      needs_cjk=spec_needs_cjk(spec))
    font_pt = float(preset.get("font_pt", 7))
    min_pt = float(preset.get("min_font_pt", 5))
    width_mm = float((spec.get("figure") or {}).get("width_mm")
                     or preset.get("width_mm", 183))
    orient = (spec.get("figure") or {}).get("orientation", "LR")
    pal_name = preset.get("palette", "okabe_ito")
    palette = palettes.get(pal_name) or palettes.get("okabe_ito") or \
        ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9"]
    kinds = sorted({(e.get("kind") or "entity")
                    for e in spec.get("entities") or []})
    legend_cats = (spec.get("legend") or {}).get("categories") or []
    kind_color = {}
    if legend_cats:
        for c in legend_cats:
            kind_color[c.get("label")] = c.get("color")
    else:
        palette = extend_palette(palette, len(kinds))
        for i, k in enumerate(kinds):
            kind_color[k] = palette[i]
    ranks = compute_ranks(spec, warnings)
    geom = fit_node_width(spec, ranks, font_pt, width_mm, orient, warnings)
    used_glyphs = sorted({r.get("type") for r in spec.get("relations") or []
                          if r.get("type")})
    # dedupe relation-glyph legend entries by display label
    # (induces/activates share the "activates" arrow glyph etc.)
    legend_glyphs = []
    for t in used_glyphs:
        lab = GLYPH_LABEL.get(t, t)
        if lab not in [x[1] for x in legend_glyphs]:
            legend_glyphs.append((t, lab))
    show_rel = (spec.get("legend") or {}).get("show_relation_glyphs", True)
    n_leg = (len(legend_glyphs) if show_rel else 0) + len(kinds)
    leg_rows = legend_rows(
        [g for _, g in legend_glyphs] if show_rel else [], kinds,
        width_mm) if n_leg else 0
    legend_h = 10.0 * leg_rows if n_leg else 0.0
    foot = (spec.get("figure") or {}).get("footnote") or ""
    foot_h = 8.0 if foot else 0.0
    pos, height_mm, orient, width_used = place_nodes(
        spec, geom, ranks, width_mm, orient, foot_h, legend_h, warnings)
    if width_used > width_mm:
        # canvas was widened to keep entities on-canvas: the legend may
        # now need fewer rows, and the height shrinks accordingly
        new_rows = legend_rows(
            [g for _, g in legend_glyphs] if show_rel else [], kinds,
            width_used) if n_leg else 0
        new_legend_h = 10.0 * new_rows if n_leg else 0.0
        height_mm -= (legend_h - new_legend_h)
        legend_h = new_legend_h
        width_mm = width_used
    max_h = float(preset.get("max_height_mm", 247))
    if height_mm > max_h:
        warnings.append("canvas height %.0fmm exceeds preset max %.0fmm; "
                        "consider splitting panels" % (height_mm, max_h))
    override_pos = (spec.get("layout") or {}).get("positions") or {}
    for eid, xy in override_pos.items():
        if eid in pos and isinstance(xy, (list, tuple)) and len(xy) == 2:
            pos[eid] = (float(xy[0]), float(xy[1]))
    return {"width_mm": width_mm, "height_mm": height_mm, "orient": orient,
            "geom": geom, "pos": pos, "kind_color": kind_color,
            "kinds": kinds, "used_glyphs": used_glyphs,
            "legend_glyphs": legend_glyphs, "show_rel": show_rel,
            "legend_h": legend_h, "foot": foot, "foot_h": foot_h,
            "chain": chain, "actual_font": actual_font, "font_pt": font_pt,
            "min_pt": min_pt, "line_pt": float(preset.get("line_pt", 1.0)),
            "dpi": int(preset.get("dpi", 600))}



def _rect_of(eid, geom, pos):
    cx, cy = pos[eid]
    w, h = geom[eid]["w"] / 2.0, geom[eid]["h"] / 2.0
    return (cx - w, cy - h, cx + w, cy + h)


def _seg_hits_rect(p, q, r, shrink=0.9):
    """Liang-Barsky segment/rect test with the box shrunk slightly so a
    connector that merely touches a border is not reported."""
    x0, y0, x1, y1 = r[0] + shrink, r[1] + shrink, r[2] - shrink, r[3] - shrink
    if x1 <= x0 or y1 <= y0:
        return False
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, p[0] - x0), (dx, x1 - p[0]),
                   (-dy, p[1] - y0), (dy, y1 - p[1])):
        if abs(pp) < 1e-12:
            if qq < 0:
                return False
            continue
        t = qq / pp
        if pp < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return t0 <= t1


def audit_layout(spec, geom, pos, orient, width_mm, height_mm,
                 routes=None):
    """Deterministic pre-export layout audit.

    Text-level beauty is subjective; three things are not: two entity boxes
    must not overlap, a containment box must not enclose a non-member, and a
    connector must not run through an entity it does not connect.  Those are
    exactly the defects a reader (or a reviewer) reads as wrong science, so
    they are reported as errors instead of being left to eyeballing.
    """
    out = {"errors": [], "warnings": [], "stats": {}}
    ents = [e.get("id") for e in spec.get("entities") or []
            if e.get("id") in pos and e.get("id") in geom]
    # 1. node/node overlap
    for i in range(len(ents)):
        for j in range(i + 1, len(ents)):
            a, b = _rect_of(ents[i], geom, pos), _rect_of(ents[j], geom, pos)
            ox = min(a[2], b[2]) - max(a[0], b[0])
            oy = min(a[3], b[3]) - max(a[1], b[1])
            if ox > 0.3 and oy > 0.3:
                out["errors"].append(
                    "entities %s and %s overlap by %.1fx%.1f mm"
                    % (ents[i], ents[j], ox, oy))
    # 2. containment exclusivity
    for g in spec.get("groups") or []:
        mem = [m for m in (g.get("members") or []) if m in pos]
        if not mem:
            continue
        xs0 = [pos[m][0] - geom[m]["w"] / 2 for m in mem]
        xs1 = [pos[m][0] + geom[m]["w"] / 2 for m in mem]
        ys0 = [pos[m][1] - geom[m]["h"] / 2 for m in mem]
        ys1 = [pos[m][1] + geom[m]["h"] / 2 for m in mem]
        box = (min(xs0) - 5, min(ys0) - 8, max(xs1) + 5, max(ys1) + 5)
        for eid in ents:
            if eid in mem:
                continue
            cx, cy = pos[eid]
            if box[0] < cx < box[2] and box[1] < cy < box[3]:
                out["errors"].append(
                    "group '%s' encloses non-member entity %s (containment "
                    "must not swallow unrelated nodes)"
                    % (g.get("id"), eid))
    # 3. connectors through unrelated nodes (checked on the FINAL route
    # when the caller supplies the routed geometry)
    for idx, rel in enumerate(spec.get("relations") or []):
        a, b = rel.get("from"), rel.get("to")
        if a not in pos or b not in pos or a == b:
            continue
        if routes is not None:
            if idx not in routes:
                continue   # drawn as an arc that bends away from boxes
            rt = routes[idx]
        else:
            rt = orth_route(pos, geom, a, b, orient, pos[a], pos[b]) or \
                [pos[a], pos[b]]
        for eid in ents:
            if eid in (a, b):
                continue
            r = _rect_of(eid, geom, pos)
            if any(_seg_hits_rect(rt[k], rt[k + 1], r)
                   for k in range(len(rt) - 1)):
                out["warnings"].append(
                    "connector %s->%s passes through entity %s"
                    % (rel.get("id") or "%s_%s" % (a, b), b, eid))
    # 4. canvas overflow
    for eid in ents:
        r = _rect_of(eid, geom, pos)
        if r[0] < 0 or r[1] < 0 or r[2] > width_mm or r[3] > height_mm:
            out["errors"].append("entity %s lies outside the canvas "
                                 "(%.0fx%.0f mm)" % (eid, width_mm,
                                                     height_mm))
    out["stats"] = {"entities": len(ents),
                    "relations": len(spec.get("relations") or []),
                    "groups": len(spec.get("groups") or [])}
    return out


# --------------------------------------------------------- schematic draw
def draw_schematic(spec, preset, palettes, warnings, fig=None, rect=None,
                   pre=None, gid_prefix=""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch
    from matplotlib.lines import Line2D

    pre = pre or prepare_schematic(spec, preset, palettes, warnings)
    pos, geom = pre["pos"], pre["geom"]
    width_mm, height_mm = pre["width_mm"], pre["height_mm"]
    font_pt, min_pt, line_pt = pre["font_pt"], pre["min_pt"], pre["line_pt"]
    kind_color, kinds = pre["kind_color"], pre["kinds"]

    if fig is None:
        plt.rcParams.update({
            "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42,
            "svg.hashsalt": "editable-relationship-schematic",
            "font.family": "sans-serif", "font.sans-serif": pre["chain"],
            "font.size": font_pt, "axes.unicode_minus": False,
            "lines.linewidth": line_pt, "axes.linewidth": line_pt,
            "figure.dpi": 100,
        })
        fig = plt.figure(figsize=(width_mm / 25.4, height_mm / 25.4))
        ax = fig.add_axes([0, 0, 1, 1])
    else:
        ax = fig.add_axes(rect)
    ax.set_xlim(0, width_mm)
    ax.set_ylim(height_mm, 0)   # y down, like paper coordinates
    ax.axis("off")
    gp = gid_prefix

    def border_point(eid, toward):
        cx, cy = pos[eid]
        w2, h2 = geom[eid]["w"] / 2, geom[eid]["h"] / 2
        dx, dy = toward[0] - cx, toward[1] - cy
        if dx == 0 and dy == 0:
            return cx, cy
        sx = w2 / abs(dx) if dx else 1e9
        sy = h2 / abs(dy) if dy else 1e9
        s = min(sx, sy)
        return cx + dx * s, cy + dy * s

    # groups (containment) behind nodes; groups may nest via "parent"
    # (e.g. Cell > Cytoplasm > Nucleus) - outer boxes are computed from
    # member nodes plus child-group boxes, and painted parents-first.
    groups = spec.get("groups") or []
    g_by_id = {g.get("id"): g for g in groups}

    def gdepth(g, seen=frozenset()):
        p = g.get("parent")
        if not p or p not in g_by_id or p in seen:
            return 0
        return 1 + gdepth(g_by_id[p], seen | {g.get("id")})

    gbox = {}
    for g in sorted(groups, key=lambda x: -gdepth(x)):
        pad = 5.0
        xs0, xs1, ys0, ys1 = [], [], [], []
        for m in g.get("members") or []:
            if m in pos:
                xs0.append(pos[m][0] - geom[m]["w"] / 2)
                xs1.append(pos[m][0] + geom[m]["w"] / 2)
                ys0.append(pos[m][1] - geom[m]["h"] / 2)
                ys1.append(pos[m][1] + geom[m]["h"] / 2)
        for c in groups:
            if c.get("parent") == g.get("id") and c.get("id") in gbox:
                cx0, cy0, cx1, cy1 = gbox[c.get("id")]
                xs0.append(cx0)
                xs1.append(cx1)
                ys0.append(cy0)
                ys1.append(cy1)
        if not xs0:
            continue
        gbox[g.get("id")] = (min(xs0) - pad, min(ys0) - pad - 3,
                             max(xs1) + pad, max(ys1) + pad)
    has_child = {g.get("id"): any(c.get("parent") == g.get("id")
                                  for c in groups) for g in groups}
    for g in sorted(groups, key=gdepth):
        if g.get("id") not in gbox:
            continue
        x0, y0, x1, y1 = gbox[g.get("id")]
        # a compartment that wraps other compartments is drawn as an
        # outline only; only leaf compartments get a light fill, so
        # nested fills never stack into a gray wash
        fill = "none" if has_child.get(g.get("id")) else "#888888"
        box = FancyBboxPatch((x0, y0), x1 - x0, y1 - y0,
                             boxstyle="round,pad=1.2",
                             linewidth=line_pt, linestyle=(0, (3, 2)),
                             edgecolor="#555555", facecolor=fill,
                             alpha=0.10 if fill != "none" else 1.0,
                             zorder=1,
                             gid=gp + "groups/%s" % g.get("id"))
        ax.add_patch(box)
        ax.text(x0 + 2, y0 + 2.5, g.get("label", ""), fontsize=min_pt,
                color="#444444", ha="left", va="top", zorder=2,
                gid=gp + "groups/%s/label" % g.get("id"))

    ends = spread_endpoints(spec, pos, geom, border_point)
    orient_m = pre.get("orient", "LR")
    y_lim = (3.0, height_mm - pre["foot_h"] - pre["legend_h"] - 2.0)
    x_lim = (3.0, width_mm - 3.0)
    routes, bypassed = compute_routes(spec, pos, geom, ends, orient_m,
                                      y_lim, warnings, x_lim=x_lim)

    audit = audit_layout(spec, geom, pos, orient_m, width_mm, height_mm,
                         routes=routes)
    for msg in audit["errors"]:
        warnings.append("layout ERROR: " + msg)
    for msg in audit["warnings"]:
        warnings.append("layout: " + msg)

    arcs = arc_for_crossings(spec, pos, geom, ends)

    # fan the plain (non-bypass) channel routes inside each channel so
    # parallel edges stay individually traceable; labels beside the bundle
    rels = spec.get("relations") or []
    chan, label_anchor = {}, {}
    for idx, rt in routes.items():
        if idx in bypassed:
            continue
        chan.setdefault(round(rt[1][0], 1), []).append(idx)
    for key, lst in chan.items():
        n = len(lst)
        gap_w = min(routes[i][3][0] - routes[i][0][0] for i in lst)
        step = 0.0 if n < 2 else \
            max(0.9, min(2.2, (gap_w - 4.0) / (n - 1)))
        span = step * (n - 1)
        mids = []
        for k, idx in enumerate(lst):
            dx = -span / 2.0 + k * step
            rt = routes[idx]
            routes[idx] = [rt[0], (rt[1][0] + dx, rt[1][1]),
                           (rt[2][0] + dx, rt[2][1]), rt[3]]
            mids.append(((rt[1][1] + rt[2][1]) / 2.0, idx))
        mids.sort()
        x_lab = max(routes[i][1][0] for i in lst) + 1.6
        placed = []
        for y, _idx in mids:
            if placed and y - placed[-1] < 4.2:
                y = placed[-1] + 4.2
            placed.append(y)
        for (_y, idx), y in zip(mids, placed):
            label_anchor[idx] = (x_lab, y)

    for idx, r in enumerate(spec.get("relations") or []):
        a, b = r.get("from"), r.get("to")
        rtype = r.get("type")
        gid = gp + "relations/%s" % (r.get("id") or "%s_%s" % (a, b))
        color = "#666666" if rtype == "regulates" else "#222222"
        dashed = (r.get("style") == "dashed")
        ls = (0, (4, 2)) if dashed else "solid"
        if a == b and a in pos:
            # self-loop (autoregulation): arc over the top of the node
            cx, cy = pos[a]
            w2, h2 = geom[a]["w"] / 2, geom[a]["h"] / 2
            p1 = (cx - w2 * 0.5, cy - h2)
            p2 = (cx + w2 * 0.5, cy - h2)
            style = "-|>" if rtype in ARROW_TYPES else "-"
            ax.annotate("", xy=p2, xytext=p1,
                        arrowprops=dict(arrowstyle=style, mutation_scale=8,
                                        linewidth=line_pt, color=color,
                                        linestyle=ls, shrinkA=0, shrinkB=0,
                                        connectionstyle="arc3,rad=0.9"),
                        zorder=3, gid=gid)
            if rtype in TBAR_TYPES:
                ax.add_line(Line2D([p2[0], p2[0]],
                                   [p2[1] - 2.4, p2[1] + 2.4],
                                   linewidth=line_pt, color=color,
                                   zorder=3, gid=gid + "/tcap"))
            if r.get("label"):
                ax.text(cx, cy - h2 - 6.5, r["label"], fontsize=min_pt,
                        ha="center", va="bottom", color="#333333",
                        zorder=4, gid=gid + "/label",
                        bbox=dict(facecolor="white", alpha=0.75, pad=0.15,
                                  edgecolor="none"))
            continue
        if idx not in ends:
            continue
        pa, pb = ends[idx]
        if idx in routes:
            route = routes[idx]
            draw_polyline(ax, route, color, ls, line_pt, gid, Line2D)
            ex, ey = route[-1]
            px_, py_ = route[-2]
            ang = math.atan2(ey - py_, ex - px_)
            ux, uy = math.cos(ang), math.sin(ang)
            if rtype in ARROW_TYPES:
                ax.annotate("", xy=(ex + ux * 0.05, ey + uy * 0.05),
                            xytext=(ex - ux * 1.4, ey - uy * 1.4),
                            arrowprops=dict(arrowstyle="-|>", mutation_scale=8,
                                            linewidth=line_pt, color=color,
                                            shrinkA=0, shrinkB=0),
                            zorder=3, gid=gid + "/head")
            elif rtype in TBAR_TYPES:
                ax.add_line(Line2D([ex + uy * 2.4, ex - uy * 2.4],
                                   [ey - ux * 2.4, ey + ux * 2.4],
                                   linewidth=line_pt, color=color, zorder=3,
                                   gid=gid + "/tcap"))
            if r.get("label"):
                lx, ly = label_anchor.get(idx) or \
                    poly_label_point(route, orient_m)
                ax.text(lx, ly, r["label"], fontsize=min_pt,
                        ha="left" if orient_m == "LR" else "left",
                        va="center" if orient_m == "LR" else "bottom",
                        color="#333333", zorder=4,
                        gid=gid + "/label",
                        bbox=dict(facecolor="white", alpha=0.85, pad=0.15,
                                  edgecolor="none"))
            continue
        rad = arcs.get(idx, 0.0)
        conn = "arc3,rad=%.3f" % rad if rad else "arc3,rad=0"
        if rtype in ARROW_TYPES:
            ax.annotate("", xy=pb, xytext=pa,
                        arrowprops=dict(arrowstyle="-|>", mutation_scale=8,
                                        linewidth=line_pt, color=color,
                                        linestyle=ls, shrinkA=0, shrinkB=0,
                                        connectionstyle=conn),
                        zorder=3, gid=gid)
        elif rtype in TBAR_TYPES:
            ax.annotate("", xy=pb, xytext=pa,
                        arrowprops=dict(arrowstyle="-", mutation_scale=8,
                                        linewidth=line_pt, color=color,
                                        linestyle=ls, shrinkA=0, shrinkB=0,
                                        connectionstyle=conn),
                        zorder=3, gid=gid)
            dx, dy = pb[0] - pa[0], pb[1] - pa[1]
            if rad:
                mx, my = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
                nx, ny = -(dy), dx
                nn = (nx * nx + ny * ny) ** 0.5 or 1.0
                mx += nx / nn * rad * ((dx * dx + dy * dy) ** 0.5) / 2
                my += ny / nn * rad * ((dx * dx + dy * dy) ** 0.5) / 2
                dx, dy = pb[0] - mx, pb[1] - my
            n = (dx * dx + dy * dy) ** 0.5 or 1.0
            ux, uy = dx / n, dy / n
            px_, py_ = -uy, ux
            bl = 2.4
            ax.add_line(Line2D([pb[0] - px_ * bl, pb[0] + px_ * bl],
                               [pb[1] - py_ * bl, pb[1] + py_ * bl],
                               linewidth=line_pt, color=color, zorder=3,
                               gid=gid + "/tcap"))
        elif rtype in LINE_TYPES:
            ax.annotate("", xy=pb, xytext=pa,
                        arrowprops=dict(arrowstyle="-", mutation_scale=8,
                                        linewidth=line_pt, color=color,
                                        linestyle=ls, shrinkA=0, shrinkB=0,
                                        connectionstyle=conn),
                        zorder=3, gid=gid)
        if r.get("label"):
            mx, my = (pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2
            # nudge the label perpendicular to the edge and back it with
            # a white box so it stays readable where edges converge
            nx, ny = -(pb[1] - pa[1]), pb[0] - pa[0]
            nn = (nx * nx + ny * ny) ** 0.5 or 1.0
            mx += nx / nn * 2.0
            my += ny / nn * 2.0
            if rad:
                mx += nx / nn * rad * 4
                my += ny / nn * rad * 4
            ax.text(mx, my - 1.5, r["label"], fontsize=min_pt, ha="center",
                    va="bottom", color="#333333", zorder=4,
                    gid=gid + "/label",
                    bbox=dict(facecolor="white", alpha=0.75, pad=0.15,
                              edgecolor="none"))

    # entity nodes
    for e in spec.get("entities") or []:
        eid = e.get("id")
        if eid not in pos:
            continue
        cx, cy = pos[eid]
        g = geom[eid]
        kind = e.get("kind") or "entity"
        color = kind_color.get(kind, "#0072B2")
        box = FancyBboxPatch((cx - g["w"] / 2, cy - g["h"] / 2),
                             g["w"], g["h"], boxstyle="round,pad=0.6",
                             linewidth=line_pt, edgecolor=color,
                             facecolor=color, alpha=0.22, zorder=5,
                             gid=gp + "entities/%s" % eid)
        ax.add_patch(box)
        ax.text(cx, cy, g["label"], fontsize=font_pt, ha="center",
                va="center", color="#111111", zorder=6,
                gid=gp + "entities/%s/label" % eid)

    # annotations (simple placement: along the top strip)
    for i, a in enumerate(spec.get("annotations") or []):
        ax.text(10.0 + i * 60.0, 6.0, a.get("text", ""),
                fontsize=min_pt, ha="left", va="center", color="#333333",
                gid=gp + "annotations/%s" % (a.get("id") or i))

    # panel label
    panel = (spec.get("figure") or {}).get("panel_label") or ""
    if panel:
        ax.text(2.0, 4.0, panel, fontsize=font_pt + 1, fontweight="bold",
                ha="left", va="center", gid=gp + "annotations/panel_label")

    # footnote (source note)
    if pre["foot"]:
        ax.text(2.0, height_mm - 3.0, pre["foot"], fontsize=min_pt,
                color="#555555", ha="left", va="bottom",
                gid=gp + "annotations/footnote")

    # legend strip
    n_leg = (len(pre["legend_glyphs"]) if pre["show_rel"] else 0) \
        + len(kinds)
    if n_leg:
        ly = height_mm - pre["foot_h"] - 8.0
        lx = 10.0
        if pre["show_rel"]:
            for t, glyph in pre["legend_glyphs"]:
                if t in TBAR_TYPES:
                    ax.add_line(Line2D([lx, lx + 8], [ly, ly],
                                       linewidth=line_pt, color="#222222",
                                       gid=gp + "legend/glyph_%s" % t))
                    ax.add_line(Line2D([lx + 8, lx + 8], [ly - 2, ly + 2],
                                       linewidth=line_pt, color="#222222",
                                       gid=gp + "legend/glyph_%s/tcap" % t))
                elif t in LINE_TYPES:
                    ax.add_line(Line2D([lx, lx + 8], [ly, ly],
                                       linewidth=line_pt, color="#222222",
                                       gid=gp + "legend/glyph_%s" % t))
                else:
                    ax.annotate("", xy=(lx + 8, ly), xytext=(lx, ly),
                                arrowprops=dict(arrowstyle="-|>",
                                                mutation_scale=8,
                                                linewidth=line_pt,
                                                color="#222222"),
                                gid=gp + "legend/glyph_%s" % t)
                ax.text(lx + 10, ly, glyph, fontsize=min_pt, va="center",
                        gid=gp + "legend/glyph_%s/label" % t)
                lx += 10 + 3.2 * len(glyph) + 8
                if lx > width_mm - 30:
                    lx = 10.0
                    ly -= 9.0   # rows grow UP into the reserved strip
        for k in kinds:
            c = kind_color.get(k, "#0072B2")
            box = FancyBboxPatch((lx, ly - 1.8), 5, 3.6,
                                 boxstyle="round,pad=0.2",
                                 edgecolor=c, facecolor=c, alpha=0.35,
                                 linewidth=line_pt,
                                 gid=gp + "legend/category_%s" % k)
            ax.add_patch(box)
            ax.text(lx + 6.5, ly, k, fontsize=min_pt, va="center",
                    gid=gp + "legend/category_%s/label" % k)
            lx += 6.5 + 3.2 * len(k) + 8
            if lx > width_mm - 30:
                lx = 10.0
                ly -= 9.0   # rows grow UP into the reserved strip

    return fig, pre["actual_font"], {"width_mm": width_mm,
                                     "height_mm": height_mm,
                                     "dpi": pre["dpi"],
                                     "layout_audit": audit}


# ------------------------------------------------------------- chart draw
def find_err_col(cols, ycol, chart):
    explicit = chart.get("error")
    if explicit:
        return explicit if explicit in cols else None
    cands = [ycol + "_err", ycol + "_sd", ycol + "_sem",
             "err_" + ycol, "sd_" + ycol, "sem_" + ycol]
    lower = {c.lower(): c for c in cols}
    for c in cands:
        if c.lower() in lower:
            return lower[c.lower()]
    return None


def draw_chart(spec, preset, palettes, warnings, fig=None, rect=None,
               gid_prefix=""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    font_req = preset.get("font_family", "DejaVu Sans")
    chain, actual_font = resolve_font(font_req, warnings,
                                      needs_cjk=spec_needs_cjk(spec))
    font_pt = float(preset.get("font_pt", 7))
    min_pt = float(preset.get("min_font_pt", 5))
    line_pt = float(preset.get("line_pt", 1.0))
    dpi = int(preset.get("dpi", 600))
    width_mm = float((spec.get("figure") or {}).get("width_mm")
                     or preset.get("width_mm", 89))
    height_mm = float((spec.get("figure") or {}).get("height_mm")
                      or width_mm * 0.68)
    gp = gid_prefix
    chart = normalize_chart(spec.get("chart") or {})
    spec_dir = os.path.dirname(os.path.abspath(
        chart.get("__spec_path", ""))) if chart.get("__spec_path") else None
    df = chart.get("data_file")
    if df and not os.path.isfile(df) and spec_dir:
        df = os.path.join(spec_dir, df)
    cols, rows = read_table(df) if df else ([], [])
    if not rows:
        raise RuntimeError("chart data file missing or empty: %s" % df)
    xcol = chart.get("x")
    ycols = chart.get("y") or []
    if isinstance(ycols, str):
        ycols = [ycols]
    ser = chart.get("series")
    kind = chart.get("kind", "bar")
    pal_name = preset.get("palette", "okabe_ito")
    palette = palettes.get(pal_name) or palettes.get("okabe_ito") or \
        ["#0072B2", "#E69F00", "#009E73", "#D55E00"]

    def num(v):
        try:
            return float(str(v).strip())
        except (TypeError, ValueError):
            return None

    # series list: {"label", "rows", "ycol"}
    series_list = []
    if ser:
        series_vals = []
        for r in rows:
            v = r.get(ser) or ""
            if v not in series_vals:
                series_vals.append(v)
        for sv in series_vals:
            series_list.append({"label": sv, "ycol": ycols[0],
                                "rows": [r for r in rows
                                         if (r.get(ser) or "") == sv]})
    elif len(ycols) > 1:
        for yc in ycols:
            series_list.append({"label": yc, "ycol": yc, "rows": rows})
    else:
        series_list.append({"label": ycols[0] if ycols else "value",
                            "ycol": ycols[0] if ycols else None,
                            "rows": rows})

    palette = extend_palette(palette, len(series_list))
    xs_num_all = [num(r.get(xcol)) for r in rows]
    x_is_num = all(v is not None for v in xs_num_all)

    own_fig = fig is None
    if own_fig:
        plt.rcParams.update({
            "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42,
            "svg.hashsalt": "editable-relationship-schematic",
            "font.family": "sans-serif", "font.sans-serif": chain,
            "font.size": font_pt, "axes.unicode_minus": False,
            "lines.linewidth": line_pt, "axes.linewidth": line_pt,
            "xtick.labelsize": min_pt, "ytick.labelsize": min_pt,
            "axes.labelsize": font_pt, "legend.fontsize": min_pt,
            "figure.dpi": 100,
        })
        fig = plt.figure(figsize=(width_mm / 25.4, height_mm / 25.4))
        ax = fig.add_axes([0.14, 0.16, 0.80, 0.74])
    else:
        ax = fig.add_axes(rect)
    for si, sd in enumerate(series_list):
        sub = sd["rows"]
        yc = sd["ycol"]
        color = palette[si % len(palette)]
        gid = gp + "data/series_%s" % sd["label"]
        err_col = find_err_col(cols, yc, chart) if yc else None
        if kind == "bar":
            all_cats = []
            for r in rows:
                c = str(r.get(xcol))
                if c not in all_cats:
                    all_cats.append(c)
            xi = [all_cats.index(str(r.get(xcol))) for r in sub]
            w = 0.8 / max(1, len(series_list))
            off = (si - (len(series_list) - 1) / 2.0) * w
            ys = [num(r.get(yc)) or 0.0 for r in sub]
            ye = ([num(r.get(err_col)) or 0.0 for r in sub]
                  if err_col else None)
            ax.bar([x + off for x in xi], ys, width=w, color=color,
                   label=sd["label"], gid=gid, edgecolor="none",
                   yerr=ye, capsize=1.5 if ye else 0,
                   error_kw={"linewidth": line_pt * 0.8,
                             "ecolor": "#333333"})
            ax.set_xticks(range(len(all_cats)))
            ax.set_xticklabels(all_cats, gid=gp + "axes/xticklabels")
        elif kind in ("line", "scatter"):
            pairs = []
            for i, r in enumerate(sub):
                xv = num(r.get(xcol)) if x_is_num else float(i)
                yv = num(r.get(yc))
                ev = num(r.get(err_col)) if err_col else None
                pairs.append((xv, yv, ev))
            pairs.sort(key=lambda t: (t[0] is None, t[0]))
            sx = [p[0] for p in pairs]
            sy = [p[1] for p in pairs]
            se = [p[2] for p in pairs] if err_col else None
            if kind == "line" and se:
                ax.errorbar(sx, sy, yerr=se, marker="o", markersize=2.5,
                            color=color, label=sd["label"], gid=gid,
                            capsize=1.5, linewidth=line_pt,
                            elinewidth=line_pt * 0.8)
            elif kind == "line":
                ax.plot(sx, sy, marker="o", markersize=2.5, color=color,
                        label=sd["label"], gid=gid)
            else:
                ax.scatter(sx, sy, s=6, color=color, label=sd["label"],
                           gid=gid)
            if not x_is_num:
                cats = [str(r.get(xcol)) for r in rows]
                seen = []
                for c in cats:
                    if c not in seen:
                        seen.append(c)
                ax.set_xticks(range(len(seen)))
                ax.set_xticklabels(seen, gid=gp + "axes/xticklabels")
        else:
            raise RuntimeError("unsupported chart kind: %s" % kind)
    ax.set_xlabel(chart.get("xlabel") or xcol or "",
                  gid=gp + "axes/xlabel")
    ax.set_ylabel(chart.get("ylabel") or (ycols[0] if ycols else ""),
                  gid=gp + "axes/ylabel")
    if len(series_list) > 1 or ser:
        leg = ax.legend(frameon=False)
        try:
            leg.set_gid(gp + "legend")
        except Exception:
            pass
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    panel = (spec.get("figure") or {}).get("panel_label") or ""
    if panel:
        ax.text(0.0, 1.04, panel, transform=ax.transAxes,
                fontsize=font_pt + 1, fontweight="bold", ha="left",
                va="bottom", gid=gp + "annotations/panel_label")
    if own_fig:
        fig.tight_layout(rect=[0, 0, 1, 0.96] if panel else None)
    return fig, actual_font, {"width_mm": width_mm,
                              "height_mm": height_mm, "dpi": dpi,
                              "data_file": df, "rows": len(rows)}


# -------------------------------------------------------- multi-panel driver
def render_panels(spec, presets, palettes, warnings):
    """Render a multi-panel figure: spec.panels[] each a sub-spec."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    top_fig = spec.get("figure") or {}
    preset = resolve_preset(spec, presets, warnings)
    panels = spec.get("panels") or []
    total_w = float(top_fig.get("width_mm") or preset.get("width_mm", 183))
    grid = top_fig.get("panel_grid")
    n = len(panels)
    if grid and isinstance(grid, list) and len(grid) == 2:
        rows_g, cols_g = int(grid[0]), int(grid[1])
    else:
        cols_g = n if n <= 2 else (2 if n <= 4 else 3)
        rows_g = (n + cols_g - 1) // cols_g
    panel_w = total_w / cols_g

    # per panel: merged sub-spec + measured height
    subs = []
    for i, p in enumerate(panels):
        merged = dict(p)
        pf = dict(top_fig)
        pf.update(p.get("figure") or {})
        pf.setdefault("panel_label", chr(ord("a") + i))
        pf.pop("panel_grid", None)
        pf["width_mm"] = panel_w
        merged["figure"] = pf
        ptype = pf.get("type", "schematic")
        if ptype == "chart":
            h = float(pf.get("height_mm") or panel_w * 0.68)
            pre = None
        else:
            pre = prepare_schematic(merged, preset, palettes, warnings)
            h = pre["height_mm"]
        subs.append({"spec": merged, "type": ptype, "h": h, "pre": pre})
    row_h = []
    for r in range(rows_g):
        hs = [subs[r * cols_g + c]["h"] for c in range(cols_g)
              if r * cols_g + c < n]
        row_h.append(max(hs) if hs else panel_w * 0.6)
    total_h = sum(row_h)
    max_h = float(preset.get("max_height_mm", 247))
    if total_h > max_h:
        warnings.append("multi-panel height %.0fmm exceeds preset max "
                        "%.0fmm; consider fewer panels per figure"
                        % (total_h, max_h))

    dpi = int(preset.get("dpi", 600))
    chain, _font_desc = resolve_font(preset.get("font_family",
                                                "DejaVu Sans"),
                                     warnings,
                                     needs_cjk=spec_needs_cjk(spec))
    plt.rcParams.update({
        "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42,
            "svg.hashsalt": "editable-relationship-schematic",
        "font.family": "sans-serif",
        "font.sans-serif": chain,
        "font.size": float(preset.get("font_pt", 7)),
        "axes.unicode_minus": False,
        "lines.linewidth": float(preset.get("line_pt", 1.0)),
        "axes.linewidth": float(preset.get("line_pt", 1.0)),
        "xtick.labelsize": float(preset.get("min_font_pt", 5)),
        "ytick.labelsize": float(preset.get("min_font_pt", 5)),
        "axes.labelsize": float(preset.get("font_pt", 7)),
        "legend.fontsize": float(preset.get("min_font_pt", 5)),
        "figure.dpi": 100,
    })
    fig = plt.figure(figsize=(total_w / 25.4, total_h / 25.4))
    actual_font = None
    y_cursor = 0.0
    for r in range(rows_g):
        for c in range(cols_g):
            i = r * cols_g + c
            if i >= n:
                continue
            sd = subs[i]
            label = (sd["spec"].get("figure") or {}).get("panel_label",
                                                        chr(ord("a") + i))
            gp = "panels/%s/" % label
            x0 = c * panel_w / total_w
            w_f = panel_w / total_w
            y1 = 1.0 - (y_cursor + sd["h"]) / total_h
            h_f = sd["h"] / total_h
            if sd["type"] == "chart":
                # leave inner margins for axes labels
                mx = 0.14 * w_f
                my = 0.16 * h_f
                rect = [x0 + mx, y1 + my, w_f - 1.4 * mx, h_f - 1.6 * my]
                fig, actual_font, _m = draw_chart(
                    sd["spec"], preset, palettes, warnings, fig=fig,
                    rect=rect, gid_prefix=gp)
            else:
                rect = [x0, y1, w_f, h_f]
                fig, actual_font, _m = draw_schematic(
                    sd["spec"], preset, palettes, warnings, fig=fig,
                    rect=rect, pre=sd["pre"], gid_prefix=gp)
        y_cursor += row_h[r]
    return fig, actual_font or "DejaVu Sans", {"width_mm": total_w,
                                               "height_mm": total_h,
                                               "dpi": dpi, "panels": n}


# ------------------------------------------------------------------ main
def render(spec_path, outdir, report_path):
    warnings = []
    spec = read_json(spec_path, default=None)
    if spec is None:
        eprint("[render] spec unreadable: %s" % spec_path)
        return 2
    try:
        import matplotlib  # noqa: F401
    except Exception as exc:
        write_json(report_path, {
            "status": "error",
            "errors": ["matplotlib unavailable: %s - cannot render; "
                       "spec left as editable source only" % exc]})
        eprint("[render] matplotlib unavailable: %s" % exc)
        return 3

    presets = load_presets()
    palettes = load_palettes()
    os.makedirs(outdir, exist_ok=True)
    out_svg = os.path.join(outdir, "figure.svg")
    out_pdf = os.path.join(outdir, "figure.pdf")
    out_png = os.path.join(outdir, "figure.png")

    try:
        if spec.get("panels"):
            fig, actual_font, meta = render_panels(spec, presets,
                                                   palettes, warnings)
        else:
            preset = resolve_preset(spec, presets, warnings)
            ftype = (spec.get("figure") or {}).get("type", "schematic")
            if ftype != "chart" and not (spec.get("entities") or []):
                write_json(report_path, {
                    "status": "error",
                    "errors": ["empty figure spec (0 entities, no "
                               "panels) - refusing to render an empty "
                               "figure; fill figure_spec.json first"],
                    "warnings": warnings})
                eprint("[render] REFUSED: empty figure spec")
                return 3
            if ftype == "chart":
                fig, actual_font, meta = draw_chart(spec, preset, palettes,
                                                    warnings)
            else:
                fig, actual_font, meta = draw_schematic(spec, preset,
                                                        palettes, warnings)
    except Exception as exc:
        write_json(report_path, {"status": "error",
                                 "errors": ["render failed: %s" % exc],
                                 "warnings": warnings})
        eprint("[render] FAILED: %s" % exc)
        return 3

    meta_common = {"Date": None, "Creator": "render_figure.py "
                   "(editable-relationship-schematic skill)"}
    fig.savefig(out_svg, format="svg", metadata=dict(meta_common))
    fig.savefig(out_pdf, format="pdf",
                metadata={"CreationDate": None, "ModDate": None,
                          "Creator": "render_figure.py"})
    fig.savefig(out_png, format="png", dpi=meta.get("dpi", 600))
    extra_formats = []
    out_eps = os.path.join(outdir, "figure.eps")
    try:
        fig.savefig(out_eps, format="eps",
                    metadata={"CreationDate": None,
                              "Creator": "render_figure.py"})
        extra_formats.append("eps")
    except Exception as exc:
        warnings.append("EPS export failed: %s" % exc)
    out_tiff = os.path.join(outdir, "figure.tiff")
    try:
        import PIL.Image  # noqa: F401 - required by the tiff writer
        fig.savefig(out_tiff, format="tiff", dpi=meta.get("dpi", 600),
                    pil_kwargs={"compression": "tiff_lzw"})
        extra_formats.append("tiff")
    except ImportError:
        warnings.append("TIFF export skipped: Pillow not installed "
                        "(recorded, not faked)")
    except Exception as exc:
        warnings.append("TIFF export failed: %s" % exc)

    # inject provenance comment (deterministic: spec hash only)
    spec_text = read_text(spec_path, default="")
    prov = "<!-- provenance: generator=render_figure.py; " \
           "spec_sha1=%s; master_source=figure_spec.json -->" % \
           sha1_text(spec_text)
    svg = read_text(out_svg, default="")
    idx = svg.find("<svg")
    if idx >= 0:
        end = svg.find(">", idx)
        svg = svg[:end + 1] + "\n" + prov + svg[end + 1:]
        write_text(out_svg, svg)

    # copy the master editable source next to the exports
    spec_copy = os.path.join(outdir, "figure_spec.json")
    try:
        shutil.copyfile(spec_path, spec_copy)
    except OSError:
        pass
    # copy bound data files for provenance (charts, incl. panels)
    data_copied = []
    units = list(spec.get("panels") or []) or [spec]
    for u in units:
        df = ((u or {}).get("chart") or {}).get("data_file")
        if df and os.path.isfile(df):
            dst = os.path.join(outdir, os.path.basename(df))
            try:
                shutil.copyfile(df, dst)
                data_copied.append(dst)
            except OSError:
                pass

    files = {}
    for p in [out_svg, out_pdf, out_png, spec_copy,
              out_eps, out_tiff] + data_copied:
        if p and os.path.isfile(p):
            files[os.path.basename(p)] = os.path.getsize(p)
    audit = (meta or {}).get("layout_audit") or {}
    if audit:
        write_json(os.path.join(outdir, "layout_audit.json"), audit)
        files["layout_audit.json"] = os.path.getsize(
            os.path.join(outdir, "layout_audit.json"))
    rep = {"status": "ok", "outdir": os.path.abspath(outdir),
           "files": files,
           "extra_formats": extra_formats,
           "font_actual": actual_font, "canvas": meta,
           "layout_audit": audit,
           "warnings": warnings}
    write_json(report_path, rep)
    eprint("[render] ok: %s (%d files, font=%s, %dx%dmm, dpi=%s)"
           % (outdir, len(files), actual_font,
              int(meta.get("width_mm", 0)), int(meta.get("height_mm", 0)),
              meta.get("dpi")))
    for w in warnings:
        eprint("  WARNING: %s" % w)
    eprint("[next] 打开 figure.png 目检（文字/连线/分组/图例），必要时改 "
           "spec 重渲染 -> python3 scripts/export_check.py --spec "
           "/app/work/figure_spec.json --figdir /app/output/figure "
           "--corpus /app/work/parsed --corpus /input --report "
           "/app/work/check/export_report.json")
    return 0


def main(argv):
    spec = outdir = report = None
    for i, a in enumerate(argv):
        if a == "--spec" and i + 1 < len(argv):
            spec = argv[i + 1]
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
        elif a == "--report" and i + 1 < len(argv):
            report = argv[i + 1]
    if not spec:
        eprint("usage: render_figure.py --spec figure_spec.json "
               "--outdir /app/output/figure "
               "--report /app/work/check/render_report.json")
        return 2
    outdir = outdir or "/app/output/figure"
    report = report or "/app/work/check/render_report.json"
    return render(spec, outdir, report)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
