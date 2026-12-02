"""Score structured-notes outputs against the independent gold standard.

Fair to both output shapes:
  --mode skill    result.json from lit-notes-anchor (claims/sections/anchors used fully)
  --mode freeform any markdown/text summary (facts matched over the whole text;
                  anchors N/A; section structure detected as gold titles present as lines)

Fact covered := some text in the right field (skill) or anywhere (freeform) contains
>=1 normalized keyword AND all of the fact's numbers (comma variants normalized).
Soft facts ({"soft": true}) count for coverage but never for accuracy penalties.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "submission" / "scripts"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _norm(s: str) -> str:
    return " ".join(re.sub(r"\s+", " ", (s or "").lower()).split())


def _norm_num(n: str) -> str:
    return _norm(str(n).replace(",", "").replace("，", ""))


def _num_in(num: str, text: str) -> bool:
    t = _norm_num(text)
    n = _norm_num(num)
    if not n:
        return True
    if n in t:
        return True
    # allow percentage / scale variants: 2,500 == 2500, 80.5 == 80.5%
    return re.search(r"(?<![\d.])" + re.escape(n.rstrip("%")) + r"(?![\d])", t) is not None


def _fact_covered(fact: dict, texts_by_field: dict[str, list[str]], free_text: str, mode: str) -> tuple[bool, str]:
    cands = texts_by_field.get(fact["field"], []) if mode == "skill" else [free_text]
    kws = [_norm(k) for k in fact.get("keywords", [])]
    for cand in cands:
        c = _norm(cand)
        if not kws or any(k in c for k in kws):
            nums = fact.get("numbers", [])
            if all(_num_in(n, c) for n in nums):
                return True, _clip(cand)
    return False, ""


def _clip(s: str, n: int = 60) -> str:
    return " ".join(s.split())[:n]


SIX_FIELDS = ["research_question", "data", "methods", "results", "conclusions", "limitations"]


def _walk_fields(obj, texts_by_field, all_texts, key_hint=""):
    """Recursively collect texts from a generic (non-skill) JSON result; keys matching a
    six-field name route the text to that field. Fair to custom output shapes."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kh = key_hint
            if str(k).lower() in SIX_FIELDS:
                kh = str(k).lower()
            _walk_fields(v, texts_by_field, all_texts, kh)
    elif isinstance(obj, list):
        for v in obj:
            _walk_fields(v, texts_by_field, all_texts, key_hint)
    elif isinstance(obj, str):
        if len(obj) > 5:
            all_texts.append(obj)
            if key_hint:
                texts_by_field.setdefault(key_hint, []).append(obj)


def score_case(case: dict, output: dict | str, mode: str, segments: list | None = None) -> dict:
    facts = case["facts"]
    gold_secs = [t for _, t in case["sections"]]
    texts_by_field: dict[str, list[str]] = {}
    out_secs: list[str] = []
    anchors_ok = anchors_tot = 0
    status = "unknown"

    if mode == "skill":
        res = output if isinstance(output, dict) else json.loads(Path(str(output)).read_text(encoding="utf-8"))
        claims = res.get("claims") or {}
        for c in claims.values():
            texts_by_field.setdefault(c.get("field", "?"), []).append(c.get("text", ""))
        out_secs = [s.get("title", "") for s in (res.get("sections") or [])]
        status = res.get("status", "unknown")
        if segments is not None:
            from textnorm import quote_match
            seg_by_id = {s["seg_id"]: s for s in segments}
            for cid, c in claims.items():
                a = c.get("anchor") or {}
                seg = seg_by_id.get(a.get("seg_id", ""))
                anchors_tot += 1
                if seg and quote_match(a.get("quote", ""), seg.get("text", "")):
                    anchors_ok += 1
        free_text = ""
    elif mode == "json":
        res = output if isinstance(output, dict) else json.loads(Path(str(output)).read_text(encoding="utf-8"))
        all_texts: list[str] = []
        _walk_fields(res, texts_by_field, all_texts)
        free_text = "\n".join(all_texts)
        status = res.get("status", "unknown") if isinstance(res, dict) else "unknown"
        titles: list[str] = []

        def _find_titles(o) -> None:
            if isinstance(o, dict):
                for k, v in o.items():
                    if str(k).lower() in ("title", "section", "heading", "name") and isinstance(v, str) and 2 < len(v) < 90:
                        titles.append(v)
                    else:
                        _find_titles(v)
            elif isinstance(o, list):
                for v in o:
                    _find_titles(v)

        _find_titles(res)
        out_secs = titles
    else:
        free_text = output if isinstance(output, str) else Path(str(output)).read_text(encoding="utf-8")
        lines = [l.strip() for l in free_text.splitlines()]
        out_secs = [l for l in lines if 0 < len(l) < 70 and (re.match(r"^#{1,6}\s", l) or re.match(r"^[\d\.]+\s+\S", l) or re.match(r"^[A-Z][A-Za-z ]{3,40}$", l))]

    covered = []
    missed = []
    for f in facts:
        if mode == "json":
            ok = False
            cands = texts_by_field.get(f["field"], []) + [free_text]
            kws = [_norm(k) for k in f.get("keywords", [])]
            for cand in cands:
                c = _norm(cand)
                if not kws or any(k in c for k in kws):
                    if all(_num_in(n, c) for n in f.get("numbers", [])):
                        ok = True
                        break
        else:
            ok, _ = _fact_covered(f, texts_by_field, free_text, mode)
        (covered if ok else missed).append(f["id"] + ("" if ok else f" ({f.get('hint', '')[:40]})"))
    hard = [f for f in facts if not f.get("soft")]
    hard_cov = [f for f in facts if not f.get("soft") and f["id"] in [c.split(" ")[0] for c in covered]]

    # section alignment: gold titles (normalized, numbering stripped) in order
    def _sec_key(t: str) -> str:
        return _norm(re.sub(r"^[\d\.]+\s*", "", t))

    gold_keys = [_sec_key(t) for t in gold_secs]
    out_keys = [_sec_key(t) for t in out_secs]
    matched = sum(1 for g in gold_keys if any(g == o or (len(g) > 6 and g in o) or (len(g) > 6 and o in g) for o in out_keys))
    in_order = 0
    cursor = 0
    for g in gold_keys:
        for i in range(cursor, len(out_keys)):
            if g == out_keys[i] or (len(g) > 6 and (g in out_keys[i] or out_keys[i] in g)):
                in_order += 1
                cursor = i + 1
                break

    fields_present = sorted({f["field"] for f in facts if f["id"] in [c.split(" ")[0] for c in covered]})
    return {
        "case_id": case["case_id"],
        "mode": mode,
        "status": status,
        "facts_covered": f"{len(covered)}/{len(facts)}",
        "hard_facts_covered": f"{len(hard_cov)}/{len(hard)}",
        "covered": covered,
        "missed": missed,
        "section_match": f"{matched}/{len(gold_secs)}",
        "section_in_order": f"{in_order}/{len(gold_secs)}",
        "anchors_valid": f"{anchors_ok}/{anchors_tot}" if anchors_tot else "n/a",
        "fields_with_coverage": fields_present,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--result", required=True, help="result.json (skill) or md/txt (freeform)")
    ap.add_argument("--mode", choices=["skill", "json", "freeform"], required=True)
    ap.add_argument("--case-id", help="score only this gold case")
    ap.add_argument("--segments", help="segments.json for anchor re-validation (skill mode)")
    args = ap.parse_args()

    gold = json.loads(Path(args.gold).read_text(encoding="utf-8"))
    segments = None
    if args.segments:
        segments = json.loads(Path(args.segments).read_text(encoding="utf-8"))
    out_path = Path(args.result)
    totals = {"facts": 0, "covered": 0, "sections": 0, "sec_match": 0, "sec_order": 0, "anchors_ok": 0, "anchors_tot": 0}
    for case in gold["cases"]:
        if args.case_id and case["case_id"] != args.case_id:
            continue
        output: object = out_path.read_text(encoding="utf-8") if out_path.suffix != ".json" or args.mode == "freeform" else json.loads(out_path.read_text(encoding="utf-8"))
        r = score_case(case, output, args.mode, segments)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        fc, ft = map(int, r["facts_covered"].split("/"))
        sm, st = map(int, r["section_match"].split("/"))
        so, _ = map(int, r["section_in_order"].split("/"))
        totals["facts"] += ft
        totals["covered"] += fc
        totals["sections"] += st
        totals["sec_match"] += sm
        totals["sec_order"] += so
        if r["anchors_valid"] != "n/a":
            ao, at = map(int, r["anchors_valid"].split("/"))
            totals["anchors_ok"] += ao
            totals["anchors_tot"] += at
    print("TOTAL facts {}/{} ({:.0%}) sections {}/{} in-order {}/{} anchors {}/{}".format(
        totals["covered"], totals["facts"], totals["covered"] / max(1, totals["facts"]),
        totals["sec_match"], totals["sections"], totals["sec_order"], totals["sections"],
        totals["anchors_ok"], totals["anchors_tot"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
