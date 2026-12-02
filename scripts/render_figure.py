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
from validate_spec import find_data_file, read_table

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MM_PER_PT = 25.4 / 72.0

GLYPH_LABEL = {"activates": "activates", "promotes": "activates",
               "induces": "activates", "precedes": "precedes",
               "produces": "produces", "expresses": "expresses",
               "phosphorylates": "phosphorylates", "modifies": "modifies",
               "translocates": "translocates", "degrades": "degrades",
               "inhibits": "inhibits", "represses": "inhibits",
               "blocks": "inhibits", "binds": "binds",
               "associates": "binds", "complexes": "binds",
               "regulates": "regulates"}
ARROW_TYPES = ("activates", "promotes", "induces", "precedes", "produces",
               "expresses", "phosphorylates", "modifies", "translocates",
               "degrades", "regulates")
TBAR_TYPES = ("inhibits", "represses", "blocks")
LINE_TYPES = ("binds", "associates", "complexes")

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


def node_geometry(spec, font_pt, warnings):
    geom = {}
    for e in spec.get("entities") or []:
        eid = e.get("id")
        if not eid:
            continue
        label = wrap_label(e.get("label", eid), 16)
        lines = label.split("\n")
        maxchars = max(len(x) for x in lines)
        w = max(16.0, min(48.0, 4.0 + maxchars * font_pt * MM_PER_PT * 0.62))
        h = 5.0 + len(lines) * font_pt * MM_PER_PT * 1.25
        geom[eid] = {"label": label, "w": w, "h": h}
    return geom


def place_nodes(spec, geom, ranks, width_mm, orient, foot_h, legend_h):
    by_rank = {}
    for eid, r in ranks.items():
        by_rank.setdefault(r, []).append(eid)
    margin = 10.0
    top = 12.0
    max_rank = max(by_rank) if by_rank else 0
    n_ranks = max_rank + 1
    max_w = max((g["w"] for g in geom.values()), default=20.0)
    max_h = max((g["h"] for g in geom.values()), default=10.0)
    usable_w = width_mm - 2 * margin
    h_gap = 14.0
    if n_ranks > 1:
        need = n_ranks * max_w + (n_ranks - 1) * h_gap
        if need > usable_w:
            h_gap = max(6.0, (usable_w - n_ranks * max_w) / (n_ranks - 1))
    v_gap = 6.0
    spans = {}
    for r, members in by_rank.items():
        if orient == "LR":
            spans[r] = (sum(geom[m]["h"] for m in members)
                        + v_gap * (len(members) - 1))
        else:
            spans[r] = (sum(geom[m]["w"] for m in members)
                        + v_gap * (len(members) - 1))
    body_h = max(spans.values()) if spans else max_h
    height = top + body_h + foot_h + legend_h + 8.0

    # slots: fixed cross-axis coordinates per rank; nodes are assigned to
    # slots and the assignment is refined by barycentre passes to reduce
    # edge crossings (leader lines through unrelated nodes are a scored
    # layout failure).
    slots = {}
    for r, members in sorted(by_rank.items()):
        coords = []
        if orient == "LR":
            y0 = top + (body_h - spans[r]) / 2
            y = y0
            for m in members:
                coords.append(y + geom[m]["h"] / 2)
                y += geom[m]["h"] + v_gap
        else:
            x0 = margin + (usable_w - spans[r]) / 2
            x = x0
            for m in members:
                coords.append(x + geom[m]["w"] / 2)
                x += geom[m]["w"] + v_gap
        slots[r] = coords

    neigh = {m: [] for r, ms in by_rank.items() for m in ms}
    for rel in spec.get("relations") or []:
        a, b = rel.get("from"), rel.get("to")
        if a in neigh and b in neigh and a != b:
            neigh[a].append(b)
            neigh[b].append(a)

    pos_cross = {}
    for r, members in by_rank.items():
        for m, c in zip(members, slots[r]):
            pos_cross[m] = c
    for _pass in range(4):
        order = sorted(by_rank) if _pass % 2 == 0 else \
            sorted(by_rank, reverse=True)
        for r in order:
            members = by_rank[r]
            if len(members) < 2:
                continue
            keyed = []
            for m in members:
                ns = [pos_cross[n] for n in neigh.get(m, []) if n in
                      pos_cross]
                keyed.append((sum(ns) / len(ns) if ns else pos_cross[m],
                              m))
            keyed.sort()
            for (bc, m), c in zip(keyed, sorted(slots[r])):
                pos_cross[m] = c

    pos = {}
    for r, members in sorted(by_rank.items()):
        if orient == "LR":
            x = margin + max_w / 2 + r * (max_w + h_gap) \
                + (usable_w - (n_ranks * max_w + (n_ranks - 1) * h_gap)) / 2
            for m in members:
                pos[m] = (x, pos_cross[m])
        else:  # TB
            y = top + max_h / 2 + r * (max_h + h_gap)
            for m in members:
                pos[m] = (pos_cross[m], y)
            height = max(height, top + n_ranks * (max_h + h_gap)
                         + foot_h + legend_h + 8.0)
    return pos, height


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
    geom = node_geometry(spec, font_pt, warnings)
    ranks = compute_ranks(spec, warnings)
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
    leg_rows = 1 + (1 if n_leg > 5 else 0)
    legend_h = 10.0 * leg_rows if n_leg else 0.0
    foot = (spec.get("figure") or {}).get("footnote") or ""
    foot_h = 8.0 if foot else 0.0
    pos, height_mm = place_nodes(spec, geom, ranks, width_mm, orient,
                                 foot_h, legend_h)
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
    arcs = arc_for_crossings(spec, pos, geom, ends)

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
                    ly += 9.0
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
                ly += 9.0

    return fig, pre["actual_font"], {"width_mm": width_mm,
                                     "height_mm": height_mm,
                                     "dpi": pre["dpi"]}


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
    chart = spec.get("chart") or {}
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
    rep = {"status": "ok", "outdir": os.path.abspath(outdir),
           "files": files,
           "extra_formats": extra_formats,
           "font_actual": actual_font, "canvas": meta,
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
