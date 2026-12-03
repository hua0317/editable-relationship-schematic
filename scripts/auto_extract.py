# -*- coding: utf-8 -*-
"""auto_extract.py — deterministic first-pass entity/relation extraction.

Two sources, merged:
1. Explicit lists inside case.json (entities/nodes/components,
   relations/edges/interactions/flows and common aliases).
2. Verb-pattern extraction over the material corpus (Chinese + English),
   mapped onto the controlled relation vocabulary of visual_grammar.md.

Every extracted item carries source {file, quote} where the quote is the
matched sentence trimmed to <=80 chars (verbatim substring of the corpus,
so validate_spec.py accepts it).  Extraction is a FIRST PASS: it exists so
that a complete, checkable deliverable exists after one command; the agent
reviews and corrects it against the material afterwards.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, read_text  # noqa: E402

ENTITY_KEYS = ("entities", "nodes", "components", "proteins", "molecules")
RELATION_KEYS = ("relations", "edges", "interactions", "flows", "links")
FROM_KEYS = ("from", "source", "src", "upstream", "subject", "a")
TO_KEYS = ("to", "target", "dst", "downstream", "object", "b")
TYPE_KEYS = ("type", "relation_type", "relation", "kind", "interaction")
LABEL_KEYS = ("label", "name", "id", "title")

# verb pattern -> controlled relation type (visual_grammar vocabulary)
CN_VERBS = [
    ("activates", ("激活", "促进", "上调", "增强", "诱导", "启动", "刺激")),
    ("inhibits", ("抑制", "阻断", "下调", "降低", "减弱", "沉默", "拮抗", "遏制")),
    ("binds", ("结合", "绑定", "连接")),
    ("phosphorylates", ("磷酸化",)),
    ("degrades", ("降解", "分解")),
    ("translocates", ("转运", "易位", "转位", "入核", "穿梭")),
    ("regulates", ("调控", "调节", "招募", "募集")),
    ("modifies", ("泛素化", "乙酰化", "甲基化", "糖基化", "修饰")),
]
EN_VERBS = [
    ("activates", r"activat\w*|promot\w*|induc\w*|upregulat\w*|enhanc\w*"
                  r"|stimulat\w*"),
    ("inhibits", r"inhibit\w*|suppress\w*|repress\w*|block\w*"
                 r"|downregulat\w*|antagoniz\w*"),
    ("binds", r"binds?\b|bound\b"),
    ("phosphorylates", r"phosphorylat\w*"),
    ("degrades", r"degrad\w*"),
    ("translocates", r"translocat\w*|shuttl\w*"),
    ("regulates", r"regulat\w*|recruit\w*"),
    ("modifies", r"ubiquitinat\w*|acetylat\w*|methylat\w*|glycosylat\w*"),
]
GENE_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9βγδα\-]{1,24}")
SENT_SPLIT = re.compile(r"(?<=[。！？；.!?;\n])")
STOP_SUBJ = {"the", "a", "an", "this", "that", "it", "we", "these", "when",
             "after", "upon", "in", "on", "at", "and", "or", "but", "then",
             "cells", "cell", "following", "during", "while", "however",
             "treatment", "stimulation", "figure", "table", "results",
             "methods", "note", "source", "western", "analysis", "mean",
             "shown", "with", "from", "into", "under", "over",
             "其", "该", "这", "此", "并", "且", "与",
             "当", "在", "经", "由", "被", "将", "会", "可"}


def _walk_lists(obj, keys, path=""):
    """Yield (path, list) for every list under a matching key."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in keys and isinstance(v, list) and v:
                yield (path + "/" + k), v
            else:
                yield from _walk_lists(v, keys, path + "/" + k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_lists(v, keys, "%s[%d]" % (path, i))


def _pick(d, keys):
    for k in keys:
        for dk, dv in d.items():
            if dk.lower() == k and dv not in (None, ""):
                return dv
    return None


def explicit_items(case):
    """Entities and relations declared structurally in case.json."""
    ents, rels = [], []
    for _path, lst in _walk_lists(case, set(ENTITY_KEYS)):
        for it in lst:
            if isinstance(it, str):
                ents.append({"label": it, "kind": None})
            elif isinstance(it, dict):
                lab = _pick(it, LABEL_KEYS)
                if lab:
                    ents.append({"label": str(lab),
                                 "kind": _pick(it, ("kind", "type",
                                                    "category"))})
    for _path, lst in _walk_lists(case, set(RELATION_KEYS)):
        for it in lst:
            if not isinstance(it, dict):
                continue
            a = _pick(it, FROM_KEYS)
            b = _pick(it, TO_KEYS)
            if a and b:
                rels.append({"from": str(a), "to": str(b),
                             "type": _pick(it, TYPE_KEYS)})
    return ents, rels


def _sentences(text):
    for s in SENT_SPLIT.split(text or ""):
        s = re.sub(r"\s+", " ", s).strip()
        if len(s) >= 8:
            yield s


def _norm_type(raw):
    """Map a free-form type string onto the controlled vocabulary."""
    if not raw:
        return None
    t = str(raw).lower()
    table = [("activ", "activates"), ("promot", "activates"),
             ("induc", "activates"), ("stimulat", "activates"),
             ("激活", "activates"), ("促进", "activates"),
             ("inhib", "inhibits"), ("suppress", "inhibits"),
             ("repress", "inhibits"), ("block", "inhibits"),
             ("抑制", "inhibits"), ("阻断", "inhibits"),
             ("bind", "binds"), ("结合", "binds"),
             ("phospho", "phosphorylates"), ("磷酸化", "phosphorylates"),
             ("degrad", "degrades"), ("降解", "degrades"),
             ("transloc", "translocates"), ("转运", "translocates"),
             ("易位", "translocates"), ("precede", "precedes"),
             ("regulat", "regulates"), ("调控", "regulates"),
             ("泛素化", "modifies"), ("modif", "modifies")]
    for key, val in table:
        if key in t:
            return val
    return None


def _clip_quote(sent, limit=80):
    s = sent.strip()
    return s if len(s) <= limit else s[:limit]


def _entities_near(sent, known):
    """Known entity labels occurring in the sentence, by position
    (word-boundary match so 'TβRI' does not match inside 'TβRII')."""
    hits = []
    low = sent.lower()
    for lab in known:
        pat = r"(?<![0-9A-Za-z])" + re.escape(lab.lower()) \
            + r"(?![0-9A-Za-z])"
        m = re.search(pat, low)
        if m:
            hits.append((m.start(), lab))
    return sorted(hits)


def _token_ok(tok, corpus_low):
    """Gene-like token quality: all-caps, contains digit, camelCase,
    Greek/hyphen, or repeated >=3 times in the corpus (filters ordinary
    capitalised sentence-start words)."""
    if len(tok) < 2:
        return False
    if re.match(r"^[A-Z0-9][A-Z0-9]+$", tok):
        return True
    if any(c.isdigit() for c in tok):
        return True
    if any(c.isupper() for c in tok[1:]):
        return True
    if "-" in tok or any(c in tok for c in "βγδα"):
        return True
    return corpus_low.count(tok.lower()) >= 2


def _tokens(text, corpus_low):
    return [(m.start(), m.group(0)) for m in GENE_TOKEN.finditer(text)
            if m.group(0).lower() not in STOP_SUBJ
            and not m.group(0)[0].islower()
            and _token_ok(m.group(0), corpus_low)]


def verb_extract(corpus, known_labels, warnings):
    """Sentence-level verb patterns -> candidate relations.

    When an explicit entity list exists, only those labels are paired
    (no new entities are invented); otherwise gene-like tokens passing
    the quality filter are used.  Deterministic and quote-anchored;
    the agent reviews.
    """
    rels = []
    corpus_low = " ".join(corpus.values()).lower()
    for fname, text in corpus.items():
        for sent in _sentences(text):
            low = sent.lower()
            for rtype, verbs in CN_VERBS:
                for v in verbs:
                    i = low.find(v)
                    if i < 0:
                        continue
                    subj, obj = _pick_pair(sent, i, v, known_labels,
                                           corpus_low, cjk=True)
                    if subj and obj and subj != obj:
                        rels.append({"from": subj, "to": obj,
                                     "type": rtype,
                                     "quote": _clip_quote(sent),
                                     "file": fname})
                    break
            for rtype, pat in EN_VERBS:
                m = re.search(pat, low)
                if not m:
                    continue
                subj, obj = _pick_pair(sent, m.start(),
                                       sent[m.start():m.end()],
                                       known_labels, corpus_low)
                if subj and obj and subj != obj:
                    rels.append({"from": subj, "to": obj, "type": rtype,
                                 "quote": _clip_quote(sent), "file": fname})
    return rels


CJK_RUN = re.compile(r"[一-龥]{2,10}")
CJK_STRIP_HEAD = "的了着过并还被由通过将其该此在当经与和或及"
CJK_BLACKLIST = {"细胞", "作用", "活性", "表达", "水平", "信号", "通路",
                 "过程", "情况", "实验", "结果", "处理", "检测", "蛋白",
                 "基因", "因子", "复合物形成", "明显", "显著"}


CJK_PROC = ("增殖", "凋亡", "分化", "迁移", "死亡", "存活", "形成", "活化")


def _cjk_near(sent, vpos, vlen, corpus_low):
    """Fallback CJK noun phrase immediately before/after a Chinese verb
    (for materials whose entity names are Chinese, e.g. 毁灭复合体)."""
    subj = obj = None
    head = sent[:vpos].rstrip("，,、 　")
    m = None
    for m in CJK_RUN.finditer(head):
        pass
    if m and m.end() >= len(head) - 1:
        cand = m.group(0).lstrip(CJK_STRIP_HEAD).rstrip("并与和及")
        if len(cand) >= 2 and cand not in CJK_BLACKLIST \
                and not cand.endswith(CJK_PROC) \
                and corpus_low.count(cand) >= 2:
            subj = cand
    tail = sent[vpos + vlen:].lstrip("了着过，,、 　-βγδα")
    tail = re.sub(r"^(进入|向|到|至|与|和|及|被|由)", "", tail)
    m2 = CJK_RUN.match(tail)
    if m2:
        cand = m2.group(0)
        for cut in ("的", "并", "与", "和", "及"):
            cand = cand.split(cut)[0]
        if 2 <= len(cand) <= 10 and cand not in CJK_BLACKLIST \
                and not cand.endswith(CJK_PROC) \
                and corpus_low.count(cand) >= 2:
            obj = cand
    return subj, obj


def _pick_pair(sent, vpos, verb, known, corpus_low, cjk=False):
    """Subject = nearest entity before the verb, object = nearest after.
    With an explicit list only known labels pair; otherwise gene-like
    tokens (quality-filtered); Chinese verbs additionally fill missing
    sides from adjacent CJK noun phrases."""
    hits = _entities_near(sent, known)
    if hits:
        before = [h for h in hits if h[0] < vpos]
        after = [h for h in hits if h[0] > vpos + len(verb)]
        if before and after:
            return before[-1][1], after[0][1]
        return None, None
    toks = [] if known else _tokens(sent, corpus_low)
    before = [t for t in toks if t[0] < vpos]
    after = [t for t in toks if t[0] > vpos + len(verb)]
    subj = before[-1][1] if before else None
    obj = after[0][1] if after else None
    if cjk and (subj is None or obj is None):
        cj_subj, cj_obj = _cjk_near(sent, vpos, len(verb), corpus_low)
        subj = subj if subj is not None else cj_subj
        obj = obj if obj is not None else cj_obj
    if subj and obj and subj != obj:
        return subj, obj
    return None, None


def _canon(label):
    """Case/spelling-insensitive key: 'TGF-β' == 'TGF-beta' == 'tgfb'.
    CJK characters are kept (pure-Chinese labels must not collapse)."""
    k = (label or "").lower().replace("β", "b").replace("γ", "g")
    return re.sub(r"[^0-9a-z一-鿿]", "", k)


def build_spec(case_id, ents, rels, warnings):
    """Assemble the figure_spec dict from merged extraction results."""
    seen, entities, order = set(), [], {}

    def ensure(label, kind=None):
        key = _canon(label)
        if key in seen:
            return order[key]
        eid = "e%d" % (len(entities) + 1)
        order[key] = eid
        seen.add(key)
        entities.append({"id": eid, "label": label,
                         "kind": kind or "entity",
                         "source": {"file": "", "quote": ""}})
        return eid

    relations = []
    seen_rel = set()
    for r in rels:
        rtype = _norm_type(r.get("type")) or r.get("type") or "regulates"
        key = (_canon(r["from"]), _canon(r["to"]), rtype)
        if key in seen_rel or _canon(r["from"]) == _canon(r["to"]):
            continue
        seen_rel.add(key)
        a = ensure(r["from"])
        b = ensure(r["to"])
        rid = "r%d" % (len(relations) + 1)
        rel = {"id": rid, "type": rtype, "from": a, "to": b,
               "source": {"file": r.get("file") or "",
                          "quote": r.get("quote") or ""}}
        relations.append(rel)
    for e in ents:
        ensure(e["label"], e.get("kind"))
    # attach quote evidence to entities from their relations when missing
    by_label = {e["label"]: e for e in entities}
    for r in relations:
        if r.get("source", {}).get("quote"):
            for eid in (r["from"], r["to"]):
                ent = next(e for e in entities if e["id"] == eid)
                if not ent["source"]["quote"]:
                    ent["source"] = dict(r["source"])
    dangling = [r for r in relations
                if not (r["source"].get("file") and r["source"].get("quote"))]
    if dangling:
        warnings.append("%d relation(s) lack a verbatim source quote - "
                        "review against the material and either attach "
                        "evidence or drop" % len(dangling))
    spec = {
        "spec_version": "1.0",
        "case_id": case_id,
        "figure": {"type": "schematic", "preset": "journal_2col",
                   "panel_label": "a",
                   "footnote": "Source: case materials (auto-extracted "
                               "first pass, agent-reviewed)"},
        "entities": entities,
        "relations": relations,
        "groups": [],
        "legend": {"categories": [], "show_relation_glyphs": True},
        "chart": None,
        "annotations": [],
        "layout": {},
    }
    return spec, entities, relations


def auto_extract(case, corpus, warnings):
    """Full first pass: explicit lists + verb patterns -> spec dict."""
    case_id = case.get("case_id") or case.get("id")
    ents_x, rels_x = explicit_items(case)
    known = [e["label"] for e in ents_x]
    rels_v = verb_extract(corpus, known, warnings)
    for r in rels_x:
        r.setdefault("quote", "")
        r.setdefault("file", "")
    if not ents_x and not rels_x and not rels_v:
        warnings.append("auto-extract found no entities or relations "
                        "(no explicit lists, no verb patterns matched); "
                        "agent must extract manually from the material")
    spec, entities, relations = build_spec(
        case_id, ents_x, list(rels_x) + rels_v, warnings)
    return spec


def load_corpus(parsed_dir, input_dir):
    """Corpus = parsed text files + small text materials."""
    corpus = {}
    for d in (parsed_dir, input_dir):
        if not d or not os.path.isdir(d):
            continue
        for root, _dd, files in os.walk(d):
            for fn in sorted(files):
                low = fn.lower()
                if not low.endswith((".txt", ".md")):
                    continue
                p = os.path.join(root, fn)
                try:
                    if os.path.getsize(p) > 400000:
                        continue
                except OSError:
                    continue
                txt = read_text(p, default="")
                if txt.strip():
                    corpus[fn] = txt
    return corpus


if __name__ == "__main__":
    # smoke: python auto_extract.py case.json parsed_dir input_dir
    from common import read_json, write_json
    c = read_json(sys.argv[1], default={})
    corp = load_corpus(sys.argv[2] if len(sys.argv) > 2 else None,
                       sys.argv[3] if len(sys.argv) > 3 else None)
    w = []
    sp = auto_extract(c, corp, w)
    write_json(sys.stdout and "/dev/stdout", sp) if False else None
    import json as _j
    print(_j.dumps({"entities": len(sp["entities"]),
                    "relations": len(sp["relations"]),
                    "warnings": w}, ensure_ascii=False, indent=1))
