#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate 1 - validate figure_spec.json against the source materials.

Deterministic checks, no LLM judgement. Every error must be fixed or
explicitly justified before rendering; exit code is 1 while any error
remains, so an unvalidated spec cannot silently become a figure.

Checks
------
schema        required keys, unique ids, dangling references, group
              members exist, chart columns exist in the data file
vocabulary    relation type is in the controlled vocabulary and maps to
              the right glyph class (activates->arrow, inhibits->T-bar,
              binds->plain line, part_of/contains->group not edge, ...)
provenance    every entity / relation / group / annotation carries
              source.file + a verbatim quote; the quote (whitespace
              normalised) must occur in the extracted source corpus
numbers       every standalone number in labels / edge labels /
              annotations must occur (float-equal) in the corpus or in
              the bound data file; gene-style tokens (p53, IL-2, H3K27)
              are not treated as numbers; an item may declare
              "allow_numbers": true + "note" to downgrade to a warning
legend        legend categories match the entity kinds actually used
              (schematic) or the series values in the data file (chart);
              color count equals category count; colors are unique
units         chart axis labels carry the declared units

Usage:
  python validate_spec.py --spec /app/work/figure_spec.json \
      --corpus /app/work/parsed --report /app/work/check/validate_report.json
"""
import csv
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, norm_text, read_json, read_text, write_json

# relation type -> glyph class (see templates/visual_grammar.md)
RELATION_TYPES = {
    "activates": "arrow", "promotes": "arrow", "induces": "arrow",
    "increases": "arrow", "enhances": "arrow", "raises": "arrow",
    "decreases": "tbar", "reduces": "tbar", "lowers": "tbar",
    "precedes": "arrow", "produces": "arrow", "expresses": "arrow",
    "phosphorylates": "arrow_label", "modifies": "arrow_label",
    "translocates": "arrow_label", "degrades": "arrow_label",
    "inhibits": "tbar", "represses": "tbar", "blocks": "tbar",
    "binds": "line", "associates": "line", "complexes": "line",
    "correlates": "line",
    "regulates": "arrow_gray",
    "part_of": "containment", "contains": "containment",
}
DIRECTED = {t for t, g in RELATION_TYPES.items()
            if g in ("arrow", "arrow_label", "tbar", "arrow_gray")}
# standalone number: not glued to letters/digits/hyphen (p53, IL-2, H3K27
# are names, not quantities)
NUM_RE = re.compile(r"(?<![A-Za-z0-9\-_.])(\d+(?:\.\d+)?)(?![A-Za-z0-9])")


LIGATURES = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi",
             "ﬄ": "ffl", "’": "'", "“": '"', "”": '"',
             "–": "-", "—": "-"}


def loose_text(s):
    """PDF-extraction tolerant normalisation: map ligatures/dashes and
    join line-break hyphenation ('phosphory- lates' -> 'phosphorylates').
    Used as a SECONDARY matching corpus; the primary match is verbatim."""
    for k, v in LIGATURES.items():
        s = s.replace(k, v)
    return re.sub(r"-\s+(?=[A-Za-z])", "", s)


def load_corpus(corpus_dirs):
    """Return (global_text, {basename: text}) whitespace-normalised."""
    texts = {}
    for d in corpus_dirs:
        if not d or not os.path.isdir(d):
            continue
        for root, _dd, files in os.walk(d):
            for fn in files:
                if not fn.lower().endswith((".txt", ".md", ".csv", ".tsv",
                                            ".json", ".yaml")):
                    continue
                p = os.path.join(root, fn)
                if os.path.getsize(p) > 4 * 1024 * 1024:
                    continue
                t = read_text(p, default="")
                if t:
                    texts[fn] = norm_text(t)
                    base = fn[:-4] if fn.lower().endswith(".txt") else fn
                    texts.setdefault(base, texts[fn])
    return norm_text(" ".join(texts.values())), texts


def corpus_numbers(global_text):
    vals = set()
    for tok in NUM_RE.findall(global_text):
        try:
            vals.add(float(tok))
        except ValueError:
            pass
    return vals


CHART_ALIASES = {
    "data_file": ("data", "datafile", "file"),
    "xlabel": ("x_label", "xLabel"),
    "ylabel": ("y_label", "yLabel"),
    "series": ("series_col", "group", "group_by"),
    "kind": ("chart_type",),
}


def normalize_chart(chart, warnings=None, where="chart"):
    """Accept common key aliases (harness agents occasionally misremember
    the canonical names) so a small schema drift does not silently drop
    axis labels or the data binding; canonical names per figure_spec.md."""
    if not isinstance(chart, dict):
        return chart
    out = dict(chart)
    for canon, aliases in CHART_ALIASES.items():
        if out.get(canon) in (None, ""):
            for a in aliases:
                if out.get(a) not in (None, ""):
                    out[canon] = out.pop(a)
                    if warnings is not None:
                        warnings.append(
                            "%s: key '%s' accepted as alias of '%s' "
                            "(canonical name per templates/figure_spec.md)"
                            % (where, a, canon))
                    break
    return out


def find_data_file(spec, spec_dir):
    chart = normalize_chart(spec.get("chart") or {})
    df = chart.get("data_file")
    if not df:
        return None
    if os.path.isfile(df):
        return df
    cand = os.path.join(spec_dir, df)
    return cand if os.path.isfile(cand) else None


def read_table(path):
    """Read CSV/TSV/JSON (or XLSX when pandas is available) into
    (columns, rows-as-dicts)."""
    low = path.lower()
    if low.endswith(".json") or low.endswith(".jsonl"):
        txt = read_text(path, default="")
        if not txt:
            return [], []
        try:
            if low.endswith(".jsonl"):
                data = [json.loads(x) for x in txt.splitlines() if x.strip()]
            else:
                data = json.loads(txt)
            if isinstance(data, dict):
                for key in ("data", "records", "rows", "values"):
                    if isinstance(data.get(key), list):
                        data = data[key]
                        break
                else:
                    # dict of parallel lists
                    if all(isinstance(v, list) for v in data.values()):
                        cols = list(data.keys())
                        n = max((len(v) for v in data.values()),
                                default=0)
                        rows = [{c: ("" if i >= len(data[c]) else
                                     str(data[c][i])) for c in cols}
                                for i in range(n)]
                        return cols, rows
            if isinstance(data, list) and data and \
                    isinstance(data[0], dict):
                cols = []
                for rec in data:
                    for k in rec.keys():
                        if k not in cols:
                            cols.append(k)
                rows = [{c: ("" if rec.get(c) is None else str(rec.get(c)))
                         for c in cols} for rec in data]
                return cols, rows
            eprint("[validate] JSON data file %s has no tabular shape "
                   "(list of objects or dict of lists)" % path)
            return [], []
        except Exception as exc:
            eprint("[validate] cannot parse JSON data %s: %s" % (path, exc))
            return [], []
    if low.endswith((".xlsx", ".xls")):
        try:
            import pandas as pd
            df = pd.read_excel(path)
            cols = [str(c) for c in df.columns]
            rows = [{str(k): ("" if pd.isna(v) else str(v))
                     for k, v in rec.items()}
                    for rec in df.to_dict(orient="records")]
            return cols, rows
        except ImportError:
            eprint("[validate] %s is Excel but pandas is unavailable; "
                   "convert to CSV or install pandas" % path)
            return [], []
        except Exception as exc:
            eprint("[validate] cannot parse Excel %s: %s" % (path, exc))
            return [], []
    txt = read_text(path, default="")
    if not txt:
        return [], []
    dialect = "excel-tab" if path.lower().endswith(".tsv") else "excel"
    try:
        rdr = csv.DictReader(io.StringIO(txt), dialect=dialect)
        rows = list(rdr)
        return list(rdr.fieldnames or []), rows
    except Exception as exc:
        eprint("[validate] cannot parse table %s: %s" % (path, exc))
        return [], []


def closest_match(quote, corpus, max_len=90):
    """Best-effort nearest corpus SNIPPET for a failed quote, so the
    agent can repair in ONE retry instead of guessing. The corpus is
    whitespace-normalised (no line structure), so anchor on the longest
    common substring and show a window around it."""
    import difflib
    if not quote or not corpus:
        return "", 0.0
    sm = difflib.SequenceMatcher(None, quote.lower(), corpus.lower(),
                                 autojunk=False)
    m = sm.find_longest_match(0, len(quote), 0, len(corpus))
    if m.size < 6:
        return "", 0.0
    lo = max(0, m.b - (max_len - m.size) // 2)
    snippet = corpus[lo:lo + max_len].strip()
    r = difflib.SequenceMatcher(None, quote.lower(), snippet.lower(),
                                autojunk=False).ratio()
    return (snippet, r) if r >= 0.40 else ("", r)


def check_source(item, kind, item_id, global_text, file_texts, errors,
                 warnings, global_loose=""):
    src = item.get("source") or {}
    quote = norm_text(src.get("quote") or "")
    quote_loose = loose_text(quote)
    sfile = src.get("file") or ""

    def in_file(ft):
        return quote in ft or quote_loose in loose_text(ft)

    def in_global():
        return quote in global_text or quote_loose in global_loose

    if not quote:
        errors.append("%s '%s' has no verbatim source.quote" % (kind, item_id))
        return
    if len(quote) < 6:
        warnings.append("%s '%s' source.quote is very short (%d chars); "
                        "use a distinctive snippet" % (kind, item_id,
                                                       len(quote)))
    if sfile:
        base = os.path.basename(sfile)
        ft = file_texts.get(base) or file_texts.get(base + ".txt")
        if ft is not None:
            if not in_file(ft):
                if in_global():
                    warnings.append("%s '%s' quote not found in declared "
                                    "file '%s' (found elsewhere in corpus)"
                                    % (kind, item_id, base))
                else:
                    hint, _ = closest_match(quote, ft)
                    errors.append("%s '%s' quote NOT found in declared "
                                  "source file '%s'%s"
                                  % (kind, item_id, base,
                                     (" | closest line in that file: \""
                                      + hint + "\"") if hint else ""))
                    return
        else:
            if in_global():
                warnings.append("%s '%s' declared source file '%s' not in "
                                "corpus; quote verified against global "
                                "corpus only" % (kind, item_id, base))
            else:
                hint, _ = closest_match(quote, global_text)
                errors.append("%s '%s' quote NOT found in corpus and "
                              "declared file '%s' unavailable%s"
                              % (kind, item_id, base,
                                 (" | closest corpus line: \"" + hint + "\"")
                                 if hint else ""))
                return
    elif not in_global():
        hint, _ = closest_match(quote, global_text)
        errors.append("%s '%s' quote NOT found in any source text%s"
                      % (kind, item_id,
                         (" | closest corpus line: \"" + hint + "\"")
                         if hint else ""))


def check_numbers(text, where, item, corpus_nums, errors, warnings):
    if not text:
        return
    if item.get("allow_numbers"):
        if item.get("note"):
            warnings.append("%s: numbers exempted by item note: %s"
                            % (where, item["note"]))
        else:
            warnings.append("%s: allow_numbers=true without a justifying "
                            "'note'" % where)
        return
    for tok in NUM_RE.findall(text):
        try:
            v = float(tok)
        except ValueError:
            continue
        if not any(abs(v - c) < 1e-9 or
                   (c != 0 and abs(v - c) / abs(c) < 1e-9)
                   for c in corpus_nums):
            errors.append("%s: number '%s' not traceable to source "
                          "materials" % (where, tok))


class _Prefixer:
    """list-like proxy that prefixes appended messages (panel tagging)."""

    def __init__(self, target, prefix):
        self.target = target
        self.prefix = prefix

    def append(self, msg):
        self.target.append((self.prefix + msg) if self.prefix else msg)


def _validate_unit(unit, spec_dir, prefix, global_text, file_texts,
                   global_loose, corpus_nums, errors, warnings, counts):
    """Validate one figure unit (a whole spec, or one panel of a
    multi-panel spec). `prefix` tags messages, e.g. 'panel b: '."""
    errors = _Prefixer(errors, prefix)
    warnings = _Prefixer(warnings, prefix)
    fig = unit.get("figure") or {}
    ftype = fig.get("type", "schematic")
    if ftype not in ("schematic", "chart"):
        errors.append("%sfigure.type must be schematic|chart, got %r"
                      % (prefix, ftype))

    entities = unit.get("entities") or []
    relations = unit.get("relations") or []
    groups = unit.get("groups") or []
    annotations = unit.get("annotations") or []
    legend = unit.get("legend") or {}
    chart = normalize_chart(unit.get("chart") or {}, warnings,
                            where="chart")

    ids = set()
    for e in entities:
        eid = e.get("id")
        if not eid:
            errors.append("entity without id")
            continue
        if eid in ids:
            errors.append("duplicate id '%s'" % eid)
        ids.add(eid)
        if not e.get("label"):
            errors.append("entity '%s' has no label" % eid)
        check_source(e, "entity", eid, global_text, file_texts,
                     errors, warnings, global_loose)
        check_numbers(e.get("label"), "entity '%s' label" % eid, e,
                      corpus_nums, errors, warnings)
    for r in relations:
        rid = r.get("id") or "?"
        rtype = r.get("type")
        if rtype not in RELATION_TYPES:
            errors.append("relation '%s' type '%s' not in controlled "
                          "vocabulary %s" % (rid, rtype,
                                             sorted(RELATION_TYPES)))
        if rtype in ("part_of", "contains"):
            errors.append("relation '%s': containment must be expressed as "
                          "a group (spec.groups), not an edge - parallel "
                          "vs containment is a scored distinction" % rid)
        for end in ("from", "to"):
            if r.get(end) not in ids:
                errors.append("relation '%s' %s='%s' does not reference a "
                              "declared entity" % (rid, end, r.get(end)))
        if r.get("from") == r.get("to") and r.get("from") is not None:
            warnings.append("relation '%s' is a self-loop on '%s'; verify "
                            "this is intended (autoregulation)"
                            % (rid, r.get("from")))
        check_source(r, "relation", rid, global_text, file_texts,
                     errors, warnings, global_loose)
        check_numbers(r.get("label"), "relation '%s' label" % rid, r,
                      corpus_nums, errors, warnings)
    group_ids = {g.get("id") for g in groups}
    for g in groups:
        gid = g.get("id") or "?"
        if not g.get("label"):
            errors.append("group '%s' has no label" % gid)
        for m in g.get("members") or []:
            if m not in ids:
                errors.append("group '%s' member '%s' is not a declared "
                              "entity" % (gid, m))
        parent = g.get("parent")
        if parent:
            if parent not in group_ids:
                errors.append("group '%s' parent '%s' is not a declared "
                              "group" % (gid, parent))
            elif parent == gid:
                errors.append("group '%s' is its own parent" % gid)
            else:
                # cycle check along the parent chain
                seen, cur = {gid}, parent
                by_id = {x.get("id"): x for x in groups}
                while cur in by_id and by_id[cur].get("parent"):
                    cur = by_id[cur]["parent"]
                    if cur in seen:
                        errors.append("group parent cycle detected at "
                                      "'%s'" % cur)
                        break
                    seen.add(cur)
        check_source(g, "group", gid, global_text, file_texts,
                     errors, warnings, global_loose)
    for a in annotations:
        aid = a.get("id") or (a.get("text") or "?")[:20]
        check_source(a, "annotation", aid, global_text, file_texts,
                     errors, warnings, global_loose)
        check_numbers(a.get("text"), "annotation '%s'" % aid, a,
                      corpus_nums, errors, warnings)

    # legend vs reality
    cats = legend.get("categories") or []
    cat_labels = [c.get("label") for c in cats]
    if len(set(cat_labels)) != len(cat_labels):
        errors.append("legend categories have duplicate labels: %s"
                      % cat_labels)
    colors = [c.get("color") for c in cats if c.get("color")]
    if len(colors) != len(set(colors)):
        errors.append("legend category colors are not unique: %s" % colors)
    if ftype == "schematic":
        used_kinds = sorted({(e.get("kind") or "entity") for e in entities})
        if cats:
            if sorted(cat_labels) != used_kinds:
                errors.append("legend categories %s do not match entity "
                              "kinds used %s (color mapping must equal "
                              "class count)" % (sorted(cat_labels),
                                                used_kinds))
        elif len(used_kinds) > 8:
            warnings.append("%d entity kinds exceed the 8-color curated "
                            "palette; colors are auto-extended, but an "
                            "explicit legend.categories is recommended"
                            % len(used_kinds))
        if relations and legend.get("show_relation_glyphs") is False:
            warnings.append("relations are drawn but legend."
                            "show_relation_glyphs is false - relation "
                            "types (arrow vs T-bar vs plain line) would "
                            "be unexplained; set it to true")
    elif ftype == "chart":
        df = find_data_file(unit, spec_dir)
        if not chart.get("data_file"):
            errors.append("chart spec has no data_file")
        elif df is None:
            errors.append("chart data_file '%s' not found on disk"
                          % chart.get("data_file"))
        else:
            cols, rows = read_table(df)
            if not cols:
                errors.append("chart data_file '%s' unreadable or empty"
                              % df)
            else:
                xcol = chart.get("x")
                ycols = chart.get("y") or []
                if isinstance(ycols, str):
                    ycols = [ycols]
                check_cols = [xcol] + ycols \
                    + ([chart.get("series")] if chart.get("series") else []) \
                    + ([chart.get("error")] if chart.get("error") else [])
                for c in check_cols:
                    if c and c not in cols:
                        errors.append("chart column '%s' not in data file "
                                      "columns %s" % (c, cols))
                ser = chart.get("series")
                if ser and ser in cols and cats:
                    series_vals = sorted({(r.get(ser) or "")
                                          for r in rows})
                    if sorted(cat_labels) != series_vals:
                        errors.append("legend categories %s do not match "
                                      "series values in data %s"
                                      % (sorted(cat_labels), series_vals))
                if not ser and len(ycols) > 1 and cats:
                    if sorted(cat_labels) != sorted(ycols):
                        errors.append("legend categories %s do not match "
                                      "the plotted y columns %s"
                                      % (sorted(cat_labels),
                                         sorted(ycols)))
                # numbers shown on axes/labels must exist in the data
                dtxt = norm_text(" ".join(
                    " ".join(str(v) for v in r.values()) for r in rows))
                dnums = corpus_numbers(dtxt)
                for a in annotations:
                    for tok in NUM_RE.findall(a.get("text") or ""):
                        v = float(tok)
                        if not any(abs(v - c) < 1e-9 for c in dnums) \
                                and not any(abs(v - c) < 1e-9
                                            for c in corpus_nums):
                            errors.append("chart annotation number '%s' "
                                          "not in data file or corpus"
                                          % tok)
        for axis in ("xlabel", "ylabel"):
            lab = chart.get(axis) or ""
            unit = (chart.get("units") or {}).get(axis[0])
            if lab and unit and unit not in lab:
                warnings.append("chart %s '%s' does not show declared unit "
                                "'%s'" % (axis, lab, unit))
        if not chart.get("ylabel"):
            warnings.append("chart has no ylabel; axis quantities/units "
                            "are scored figure elements")
        if not chart.get("xlabel"):
            warnings.append("chart has no xlabel; axis quantities/units "
                            "are scored figure elements")

    if ftype == "schematic" and not entities:
        errors.append("schematic spec has no entities - the figure would "
                      "be empty; fill the workorder from the source "
                      "materials first")
    if ftype == "schematic" and not relations and len(entities) > 1:
        warnings.append("schematic has entities but no relations; a pure "
                        "entity pile-up is usually a wrong reading of the "
                        "task (mechanism/flow expected)")
    counts["entities"] += len(entities)
    counts["relations"] += len(relations)
    counts["groups"] += len(groups)
    counts["annotations"] += len(annotations)
    counts["legend_categories"] += len(cats)


def validate(spec_path, corpus_dirs, report_path):
    errors, warnings = [], []
    spec = read_json(spec_path, default=None)
    if spec is None:
        write_json(report_path, {"status": "error",
                                 "errors": ["spec unreadable: %s"
                                            % spec_path],
                                 "warnings": []})
        return 1
    global_text, file_texts = load_corpus(corpus_dirs)
    global_loose = loose_text(global_text)
    corpus_nums = corpus_numbers(global_text)
    if not global_text:
        warnings.append("empty source corpus; quote/number checks cannot "
                        "verify anything - extracted text missing?")
    spec_dir = os.path.dirname(os.path.abspath(spec_path))

    panels = spec.get("panels") or []
    if panels:
        units = []
        for i, p in enumerate(panels):
            if not isinstance(p, dict):
                errors.append("panels[%d] is not an object" % i)
                continue
            units.append((p, "panel %s: "
                          % ((p.get("figure") or {}).get("panel_label")
                             or chr(ord("a") + i))))
    else:
        units = [(spec, "")]
    counts = {"entities": 0, "relations": 0, "groups": 0,
              "annotations": 0, "legend_categories": 0}
    for unit, prefix in units:
        _validate_unit(unit, spec_dir, prefix, global_text, file_texts,
                       global_loose, corpus_nums, errors, warnings, counts)

    rep = {"status": "error" if errors else "pass",
           "spec": os.path.abspath(spec_path),
           "panels": len(panels) if panels else 1,
           "counts": counts,
           "errors": errors, "warnings": warnings}
    write_json(report_path, rep)
    eprint("[validate] %s: %d errors, %d warnings"
           % (rep["status"], len(errors), len(warnings)))
    for e_ in errors:
        eprint("  ERROR: %s" % e_)
    for w in warnings:
        eprint("  WARNING: %s" % w)
    if errors:
        eprint("[next] 按上方 ERROR 修正 figure_spec.json 后重跑本门禁")
    else:
        eprint("[next] python3 scripts/render_figure.py --spec "
               "/app/work/figure_spec.json --outdir /app/output/figure "
               "--report /app/work/check/render_report.json")
    return 1 if errors else 0


def main(argv):
    spec = report = None
    corpus = []
    for i, a in enumerate(argv):
        if a == "--spec" and i + 1 < len(argv):
            spec = argv[i + 1]
        elif a == "--report" and i + 1 < len(argv):
            report = argv[i + 1]
        elif a == "--corpus" and i + 1 < len(argv):
            corpus.append(argv[i + 1])
    if not spec:
        eprint("usage: validate_spec.py --spec figure_spec.json "
               "--corpus /app/work/parsed [--corpus /input] "
               "--report report.json")
        return 2
    report = report or "/app/work/check/validate_report.json"
    return validate(spec, corpus or ["/app/work/parsed", "/input"], report)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
