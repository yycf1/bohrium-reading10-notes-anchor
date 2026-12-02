"""Section skeleton: detect the paper's own section structure from stitched segments.

Two independent methods are combined and cross-checked:
  A. font-based  – segments already classified as `heading`/`title` by the PDF extractor
  B. pattern-based – short standalone segments matching numbered/named heading patterns
Disagreements between the methods are kept in `outline.disagreements` so a reviewer can
audit the split. Every outline entry carries the anchor (seg_id/page/bbox/quote) of the
heading text itself, so the section split can be independently re-verified.

Subcommands:
  build   – read segments.json, write outline.json + annotated segments (sec_id per segment)
  audit   – recompute outline from scratch and diff against outline.json (independent check)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FRONT_SEC_ID = "S0"
REF_SEC_ID = "SREF"
APP_SEC_PREFIX = "SAPP"

NUM_EN_RE = re.compile(r"^(\d{1,2})(?:\.(\d{1,2}))?(?:\.\d{1,2})?\.?\s+(\S.*)$")
ROMAN_RE = re.compile(r"^((?:I|II|III|IV|V|VI|VII|VIII|IX|X))\.?\s+(\S.*)$")
NUM_CN_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2})?)[、．.]?\s*([\u4e00-\u9fa5].{0,40})$")
ALLCAPS_RE = re.compile(r"^[A-Z][A-Z\s&\-]{3,48}$")
REF_TITLE_RE = re.compile(r"^(?:\d+\.?\s*)?(?:references|bibliography|参考文献|literature\s+cited)\s*$", re.I)
APPENDIX_RE = re.compile(r"^(?:appendix|附录|supplementary|supporting\s+information)\b", re.I)
SPECIAL_HEADINGS: list[tuple[str, str, int]] = [
    ("abstract", "Abstract", 1),
    ("摘要", "Abstract", 1),
    ("introduction", "Introduction", 1),
    ("引言", "Introduction", 1),
    ("background", "Background", 1),
    ("preliminaries", "Preliminaries", 1),
    ("related work", "Related Work", 1),
    ("methods?", "Methods", 1),
    ("methodology", "Methods", 1),
    ("方法", "Methods", 1),
    ("materials and methods", "Methods", 1),
    ("experiments?", "Experiments", 1),
    ("experimental", "Experiments", 1),
    ("实验", "Experiments", 1),
    ("results?", "Results", 1),
    ("结果", "Results", 1),
    ("discussion", "Discussion", 1),
    ("讨论", "Discussion", 1),
    ("conclusions?", "Conclusions", 1),
    ("结论", "Conclusions", 1),
    ("acknowledg", "Acknowledgements", 1),
    ("致谢", "Acknowledgements", 1),
    ("limitations", "Limitations", 1),
    ("appendix", "Appendix", 1),
    ("keywords?", "Keywords", 1),
    ("关键词", "Keywords", 1),
    ("key words", "Keywords", 1),
]
# Publisher run-in headings (Nature style): label starts the paragraph, body follows on the same line.
RUNIN_LABELS = ["Materials and methods", "Results", "Discussion", "Methods", "Introduction",
                "Conclusions", "Conclusion", "Abstract", "Data availability", "Acknowledgements", "References",
                "结果", "讨论", "方法", "结论", "引言", "摘要"]
FONT_HEADING_FLOOD_LIMIT = 40
TERMINAL_PUNCT = (".", "?", "!", "。", "？", "！", "；", ";", ",")


def _norm(s: str) -> str:
    return " ".join((s or "").split())


def _clean_title(s: str) -> str:
    """Strip private-use / replacement glyphs that fonts emit for bullets and spaces."""
    return re.sub(r"[\uf000-\uf8ff\ufffd\u2028\u2029]+", " ", s or "").strip()


def _looks_like_heading_text(text: str) -> bool:
    t = _norm(text)
    if not t or len(t) > 90:
        return False
    if len(t.split()) > 14:
        return False
    if t.rstrip()[-1:] in TERMINAL_PUNCT and not REF_TITLE_RE.match(t):
        return False
    return True


def _classify_heading(text: str) -> dict[str, Any] | None:
    """Pattern-based heading classification. Returns {'num','sub','title','level','kind'} or None."""
    t = _norm(text)
    if not _looks_like_heading_text(t):
        return None
    if REF_TITLE_RE.match(t):
        return {"num": None, "sub": None, "title": t, "level": 1, "kind": "references"}
    m = NUM_EN_RE.match(t)
    if m:
        title = _norm(m.group(3))
        if title and title[0].isupper() and _looks_like_heading_text(t):
            return {"num": m.group(1), "sub": m.group(2), "title": t, "level": 2 if m.group(2) else 1, "kind": "numbered"}
    m = NUM_CN_RE.match(t)
    if m:
        title = _norm(m.group(2))
        if len(title) >= 2 and _looks_like_heading_text(t):
            sub = "." in (m.group(1) or "")
            return {"num": m.group(1).split(".")[0], "sub": m.group(1).split(".")[1] if sub else None,
                    "title": t, "level": 2 if sub else 1, "kind": "numbered_cn"}
    low = t.lower().rstrip(":")
    for key, name, lvl in SPECIAL_HEADINGS:
        if low == key or low.startswith(key + ":"):
            return {"num": None, "sub": None, "title": t, "level": lvl, "kind": "named"}
    if ROMAN_RE.match(t) and _looks_like_heading_text(t):
        return {"num": None, "sub": None, "title": t, "level": 1, "kind": "roman"}
    if ALLCAPS_RE.match(t) and 1 <= len(t.split()) <= 6 and not any(c.isdigit() for c in t):
        return {"num": None, "sub": None, "title": t, "level": 1, "kind": "allcaps"}
    if APPENDIX_RE.match(t):
        return {"num": None, "sub": None, "title": t, "level": 1, "kind": "appendix"}
    return None


def _runin_heading(text: str) -> str | None:
    """Detect publisher run-in headings: 'Results We train MetNet-2 ...' (label + body on one line)."""
    for lab in RUNIN_LABELS:
        if text.startswith(lab) and len(text) > len(lab) + 40:
            rest = text[len(lab):].lstrip()
            if not rest:
                continue
            if rest[0].isdigit() and lab == "References":
                return lab  # 'References 1. Alléon, ...' – numbered entry list follows on the same line
            if rest[0].isupper() or "\u4e00" <= rest[0] <= "\u9fff":
                return lab
    return None


def _next_sec_id(existing: set[str], prefix: str = "S") -> str:
    i = 1
    while f"{prefix}{i}" in existing:
        i += 1
    return f"{prefix}{i}"


def build_outline(segments: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge three heading signals: font classification (A), heading patterns (B), run-in labels (C).

    Robustness rules learned on real materials:
      - font headings whose text is <=2 chars (figure panel labels 'a','b') are never sections
      - if the extractor flags a heading flood (>40 font headings, e.g. per-line Chinese blocks),
        font-only headings without pattern support are demoted back to body text
      - publisher run-in headings ('Results We train ...') open a section at the segment start
    """
    sections: list[dict[str, Any]] = []
    disagreements: list[dict[str, Any]] = []
    seen_ids: set[str] = {FRONT_SEC_ID}
    sections.append({
        "sec_id": FRONT_SEC_ID,
        "level": 0,
        "title": "Front Matter (title/abstract)",
        "kind": "front",
        "methods": ["fixed"],
        "heading_seg_id": None,
        "anchor": None,
    })
    in_refs = False

    font_headings = [s for s in segments if s.get("kind") == "heading"]
    panel_labels = {s["seg_id"] for s in font_headings if len(_norm(s.get("text", ""))) <= 2}
    flood_mode = len([s for s in font_headings if s["seg_id"] not in panel_labels]) > FONT_HEADING_FLOOD_LIMIT
    if panel_labels:
        disagreements.append({
            "issue": "panel_label_headings_rejected",
            "count": len(panel_labels),
            "seg_ids": sorted(panel_labels)[:10],
            "resolution": "single/dual-char font headings are figure panel labels, not sections",
        })
    if flood_mode:
        disagreements.append({
            "issue": "font_heading_flood_suppressed",
            "font_heading_count": len(font_headings),
            "resolution": f">{FONT_HEADING_FLOOD_LIMIT} font headings detected (per-line blocks); "
                          "font-only headings demoted, pattern-supported ones kept",
        })

    for seg in segments:
        kind = seg.get("kind", "")
        text = seg.get("text", "")
        pat = _classify_heading(text)
        is_font_heading = kind == "heading" and seg["seg_id"] not in panel_labels
        if flood_mode and is_font_heading and not pat:
            is_font_heading = False  # demote: flood mode keeps only pattern-supported font headings
        runin = _runin_heading(text) if kind in ("paragraph", "abstract") else None

        if pat and pat["kind"] == "references":
            in_refs = True
        if kind == "heading" and REF_TITLE_RE.match(text):
            in_refs = True

        if is_font_heading or (pat and not in_refs) or runin:
            span = seg.get("source_spans", [{}])[0]
            methods = ([] if not is_font_heading else ["font"]) + (["pattern"] if pat else [])
            if pat and pat["kind"] == "references":
                sid, title, s_kind, level = REF_SEC_ID, text[:120], "references", 1
                methods = methods or ["pattern"]
            elif runin == "References" and not pat and not is_font_heading:
                sid, title, s_kind, level = REF_SEC_ID, "References", "references", 1
                methods = ["runin"]
            elif pat and pat["kind"] == "appendix":
                sid, title, s_kind, level = _next_sec_id(seen_ids, APP_SEC_PREFIX), text[:120], "appendix", (pat or {}).get("level", 1)
            elif runin and not pat and not is_font_heading:
                sid, title, s_kind, level = _next_sec_id(seen_ids), runin, "runin", 1
                methods = ["runin"]
            else:
                sid, title, s_kind = _next_sec_id(seen_ids), text[:120], (pat or {}).get("kind", "font")
                level = (pat or {}).get("level", 1)
            seen_ids.add(sid)
            new_sec = {
                "sec_id": sid,
                "level": level,
                "title": _clean_title(title),
                "kind": s_kind,
                "methods": methods or ["runin"],
                "heading_seg_id": seg["seg_id"],
                "anchor": {"seg_id": seg["seg_id"], "page": span.get("page"), "bbox": span.get("bbox"),
                           "quote": (runin or text)[:120]},
            }
            if pat and pat.get("num"):
                try:
                    if pat.get("sub") is None:
                        new_sec["_num"] = int(pat["num"])  # level-1 numbering joins the coherence check
                    else:
                        new_sec["_parent_num"] = int(pat["num"])  # x.y subsections attach to parent x
                except ValueError:
                    pass
            sections.append(new_sec)
            seg["sec_id"] = sid
            if kind != "heading" and (pat or runin):
                seg["heading_by_pattern"] = True
            in_refs = in_refs or s_kind == "references" or (pat is not None and pat["kind"] == "references") or bool(REF_TITLE_RE.match(text))
            continue
        seg["sec_id"] = sections[-1]["sec_id"] if sections else FRONT_SEC_ID
        if in_refs:
            seg["in_references"] = True

    # Numbering coherence: level-1 numbered sections must run 1,2,3,...
    # Keep the longest increasing subsequence; demote headings whose number breaks it
    # (body lines starting with a digit are the classic false positive on Chinese two-column PDFs).
    numbered = [s for s in sections
                if s["kind"] in ("numbered", "numbered_cn") and isinstance(s.get("_num"), int)]
    if len(numbered) >= 3:
        nums = [s["_num"] for s in numbered]
        n = len(nums)
        dp = [1] * n
        prev = [-1] * n
        for i in range(n):
            for j in range(i):
                if nums[j] < nums[i] and dp[j] + 1 > dp[i]:
                    dp[i] = dp[j] + 1
                    prev[i] = j
        best = max(range(n), key=lambda i: dp[i])
        keep: set[int] = set()
        k = best
        while k != -1:
            keep.add(k)
            k = prev[k]
        keep_idx = {id(numbered[i]) for i in keep}
        demoted = [s for s in numbered if id(s) not in keep_idx]
        if demoted:
            survivors = [s for s in sections]
            for d in demoted:
                pos = survivors.index(d)
                # subsections (x.y) whose parent number disappeared lose their parent: demote them too
                if d.get("_num") is not None:
                    orphans = [x for x in survivors
                               if x.get("_parent_num") == d["_num"] and x.get("level", 1) == 2
                               and survivors.index(x) > pos]
                    for o in orphans:
                        o["_orphan_demote"] = True
                d["_demote"] = True
            keep_secs = [s for s in survivors if not s.get("_demote") and not s.get("_orphan_demote")]
            dropped = [s for s in survivors if s.get("_demote") or s.get("_orphan_demote")]
            dropped_ids = {s["sec_id"] for s in dropped}
            if dropped_ids:
                remap: dict[str, str] = {}
                last = FRONT_SEC_ID
                for s in survivors:
                    if s["sec_id"] in dropped_ids:
                        remap[s["sec_id"]] = last
                    else:
                        last = s["sec_id"]
                for seg in segments:
                    if seg.get("sec_id") in remap:
                        seg["sec_id"] = remap[seg["sec_id"]]
                sections = keep_secs
                disagreements.append({
                    "issue": "numbering_coherence_demoted",
                    "demoted": [{"sec_id": s["sec_id"], "title": s["title"][:40]} for s in dropped],
                    "resolution": "kept the longest increasing 1,2,3,... numbering chain; "
                                  "out-of-order numbered headings treated as body text",
                })

    # annotate page spans + stats per section
    sec_pages: dict[str, set[int]] = {}
    sec_words: dict[str, int] = {}
    sec_segcount: dict[str, int] = {}
    for seg in segments:
        sid = seg.get("sec_id", FRONT_SEC_ID)
        pages = {sp.get("page") for sp in seg.get("source_spans", []) if sp.get("page")}
        sec_pages.setdefault(sid, set()).update(pages)
        sec_words[sid] = sec_words.get(sid, 0) + len(seg.get("text", "").split())
        sec_segcount[sid] = sec_segcount.get(sid, 0) + 1
    for sec in sections:
        sid = sec["sec_id"]
        pages_sorted = sorted(p for p in sec_pages.get(sid, set()) if p)
        sec["page_span"] = [pages_sorted[0], pages_sorted[-1]] if pages_sorted else None
        sec["word_count"] = sec_words.get(sid, 0)
        sec["segment_count"] = sec_segcount.get(sid, 0)

    body_secs = [s for s in sections if s["kind"] not in ("front", "references")]
    confidence = "high" if len(body_secs) >= 3 else ("medium" if body_secs else "low")
    pattern_only = [s for s in sections if s["methods"] == ["pattern"]]
    if pattern_only:
        disagreements.append({
            "issue": "pattern_only_headings",
            "count": len(pattern_only),
            "sections": [s["sec_id"] for s in pattern_only],
            "resolution": "kept as sections; heading style matched numbering/named patterns",
        })
    return {
        "sections": sections,
        "disagreements": disagreements,
        "confidence": confidence,
        "detection_methods": ["font-size classification (extractor)", "heading pattern match (this module)"],
        "front_sec_id": FRONT_SEC_ID,
        "ref_sec_id": REF_SEC_ID,
    }


def cmd_build(args: argparse.Namespace) -> None:
    work = Path(args.work)
    segments = json.loads((work / "segments.json").read_text(encoding="utf-8"))
    outline = build_outline(segments)
    (work / "outline.json").write_text(json.dumps(outline, ensure_ascii=False, indent=1), encoding="utf-8")
    (work / "segments.json").write_text(json.dumps(segments, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.quiet:
        return
    print(f"outline: {len(outline['sections'])} sections, confidence={outline['confidence']}")
    for s in outline["sections"]:
        pg = s.get("page_span")
        pgs = f"p{pg[0]}-{pg[1]}" if pg else "p?"
        print(f"  {s['sec_id']:<8} L{s['level']} {pgs:<8} {s['word_count']:>5}w  {s['title'][:60]}  [{'+'.join(s['methods'])}]")
    if outline["disagreements"]:
        print(f"disagreements: {len(outline['disagreements'])} (see outline.json)")


def cmd_audit(args: argparse.Namespace) -> None:
    """Independent re-computation: rebuild from segments.json and diff against outline.json."""
    work = Path(args.work)
    segments = json.loads((work / "segments.json").read_text(encoding="utf-8"))
    stored = json.loads((work / "outline.json").read_text(encoding="utf-8"))
    fresh = build_outline(segments)
    stored_titles = [s["title"] for s in stored["sections"]]
    fresh_titles = [s["title"] for s in fresh["sections"]]
    same = stored_titles == fresh_titles
    print(f"audit: stored={len(stored_titles)} fresh={len(fresh_titles)} identical={same}")
    if not same:
        for i in range(max(len(stored_titles), len(fresh_titles))):
            a = stored_titles[i] if i < len(stored_titles) else "<none>"
            b = fresh_titles[i] if i < len(fresh_titles) else "<none>"
            if a != b:
                print(f"  diff @{i}: stored={a[:50]!r} fresh={b[:50]!r}")
    # verify every heading anchor quote resolves to its seg (quote containment, not prefix equality:
    # run-in headings anchor with the label only while the segment holds the whole paragraph)
    bad = []
    seg_by_id = {s["seg_id"]: s for s in segments}
    from textnorm import quote_match
    for s in stored["sections"]:
        anc = s.get("anchor") or {}
        sid = anc.get("seg_id")
        if sid and (sid not in seg_by_id or not quote_match(anc.get("quote", ""), seg_by_id[sid].get("text", ""))):
            bad.append(s["sec_id"])
    print(f"heading anchors resolved: {len(stored['sections']) - len(bad) - sum(1 for s in stored['sections'] if not s.get('anchor'))}/{sum(1 for s in stored['sections'] if s.get('anchor'))}")
    if bad:
        print(f"unresolved heading anchors: {bad}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--work", required=True)
    b.add_argument("--quiet", action="store_true")
    b.set_defaults(func=cmd_build)
    a = sub.add_parser("audit")
    a.add_argument("--work", required=True)
    a.set_defaults(func=cmd_audit)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
