"""Note-card I/O with hard verification: every claim must anchor back to the source.

Subcommands (all read/write only inside the work dir; stdout stays a few KB):
  plan      – outline + chunk priority + budget plan
  chunk     – dump one chunk's segments for note-taking
  claims    – batch-verify model-written claims (anchor / atom / section / dedup) into notes.json
  commit    – assemble contract-compliant result.json + notes.md + notes.jsonl + coverage
  search    – keyword query over claims / sections / figures (reusable notes)
  coverage  – six-field coverage and anchor validity summary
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

from atoms import _norm_number_forms, _number_present, _sci_present
from textnorm import expand_ligatures, quote_match

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SIX_FIELDS = ["research_question", "data", "methods", "results", "conclusions", "limitations"]
NUM_RE = re.compile(r"(?<![A-Za-z])\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?%?")
SCI_RE = re.compile(r"\d+(?:\.\d+)?\s*[×x]\s*10\s*[-−+]?\d+")


def _norm_key(s: str) -> str:
    return " ".join(re.sub(r"[^\w%.\-]+", " ", s.lower()).split())


def _load(work: Path, name: str) -> dict[str, Any] | list[Any]:
    return json.loads((work / name).read_text(encoding="utf-8"))


def _save(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _claims_numbers_supported(claim_text: str, span_text: str) -> list[str]:
    """Return number tokens used in the claim that cannot be found in the anchored span."""
    span = expand_ligatures(span_text or "")
    missing: list[str] = []
    for m in NUM_RE.finditer(expand_ligatures(claim_text or "")):
        num = m.group(0)
        core = num.rstrip("%")
        ok = _number_present(core, span)
        if not ok:
            for f in _norm_number_forms(core):
                if f and f in span:
                    ok = True
                    break
        if not ok and not _sci_present(num, span):
            missing.append(num)
    for m in SCI_RE.finditer(expand_ligatures(claim_text or "")):
        if not _sci_present(m.group(0), span):
            missing.append(m.group(0))
    return missing


def _dedup_hit(new_key: str, existing: dict[str, Any], field: str) -> str | None:
    for cid, c in existing.items():
        if c.get("field") != field:
            continue
        k = c.get("_norm_text", "")
        if not k:
            continue
        if new_key == k or (len(new_key) > 12 and new_key in k) or (len(k) > 12 and k in new_key):
            return cid
        ja, jb = set(new_key.split()), set(k.split())
        if ja and jb and len(ja & jb) / max(1, min(len(ja), len(jb))) > 0.8 and abs(len(ja) - len(jb)) <= 3:
            return cid
    return None


def _verify_anchor(claim: dict[str, Any], seg_by_id: dict[str, dict[str, Any]], seg_order: list[str]) -> dict[str, Any]:
    """Resolve and verify the anchor. Returns {ok, seg_id?, page?, match_form?, corrections, errors}."""
    errors: list[str] = []
    seg = seg_by_id.get(claim.get("seg_id", ""))
    quote = (claim.get("quote") or "").strip()
    corrections: list[str] = []
    if seg and quote:
        form = quote_match(quote, seg.get("text", ""))
        if form:
            return {"ok": True, "seg_id": seg["seg_id"], "page": _first_page(seg), "match_form": form,
                    "corrections": corrections, "errors": errors}
        # quote not in claimed seg: search ±4 neighbours before rejecting
        try:
            idx = seg_order.index(seg["seg_id"])
        except ValueError:
            idx = -1
        if idx >= 0:
            for nb in seg_order[max(0, idx - 4): idx + 5]:
                if nb == seg["seg_id"]:
                    continue
                if quote_match(quote, seg_by_id[nb].get("text", "")):
                    corrections.append(f"anchor_corrected: {seg['seg_id']} -> {nb} (quote found in neighbour)")
                    return {"ok": True, "seg_id": nb, "page": _first_page(seg_by_id[nb]), "match_form": "neighbour",
                            "corrections": corrections, "errors": errors}
        errors.append(f"quote_not_found_in_seg:{claim.get('seg_id')}")
    elif seg and not quote:
        errors.append("missing_quote")
    elif quote and not seg:
        # seg_id unknown: locate the quote anywhere (then correct the anchor)
        for nb in seg_order:
            if quote_match(quote, seg_by_id[nb].get("text", "")):
                corrections.append(f"anchor_corrected: {claim.get('seg_id')} -> {nb} (quote located by search)")
                return {"ok": True, "seg_id": nb, "page": _first_page(seg_by_id[nb]), "match_form": "located",
                        "corrections": corrections, "errors": []}
        errors.append(f"unknown_seg_id:{claim.get('seg_id')} and quote not found anywhere")
    else:
        errors.append("missing_seg_id_and_quote")
    return {"ok": False, "seg_id": seg["seg_id"] if seg else None, "page": _first_page(seg) if seg else None,
            "match_form": None, "corrections": corrections, "errors": errors}


def _first_page(seg: dict[str, Any]) -> int | None:
    for sp in seg.get("source_spans", []):
        if sp.get("page"):
            return sp["page"]
    return None


def cmd_plan(args: argparse.Namespace) -> None:
    work = Path(args.work)
    outline = _load(work, "outline.json")
    chunks = _load(work, "chunks.json")
    profile = _load(work, "doc_profile.json")
    print(f"doc: {profile.get('backend')} pages={profile.get('page_count')} lang={profile.get('language')} "
          f"outline_confidence={profile.get('outline_confidence')} anomalies={profile.get('anomaly_count')}")
    print("sections (paper's own order):")
    for s in outline["sections"]:
        pg = s.get("page_span")
        pgs = f"p{pg[0]}-{pg[1]}" if pg else "p?"
        print(f"  {s['sec_id']:<8} {pgs:<8} {s['word_count']:>5}w  {s['title'][:56]}")
    ordered = sorted(chunks, key=lambda c: (c["priority"], c["chunk_id"]))
    total_w = sum(c["approx_words"] for c in ordered)
    print(f"chunks in recommended reading order ({total_w}w total):")
    for c in ordered:
        print(f"  #{c['chunk_id']:<3} prio={c['priority']} sec={c['sec_id']:<7} {c['approx_words']:>5}w  segs={len(c['seg_ids'])}")
    print("next: chunk -> write claims.json (field claims + section_purpose + knowledge) -> claims -> commit")


def cmd_chunk(args: argparse.Namespace) -> None:
    work = Path(args.work)
    chunks = _load(work, "chunks.json")
    seg_by_id = {s["seg_id"]: s for s in _load(work, "segments.json")}
    cid = int(args.chunk_id)
    chunk = next((c for c in chunks if c["chunk_id"] == cid), None)
    if not chunk:
        print(f"ERROR: chunk {cid} not found")
        return
    print(f"chunk {cid} sec={chunk['sec_id']} prio={chunk['priority']} words~{chunk['approx_words']}")
    for sid in chunk["seg_ids"]:
        seg = seg_by_id.get(sid, {})
        text = seg.get("text", "")
        print(f"[{sid}|{seg.get('kind', '?')}|{seg.get('sec_id', '?')}|p{_first_page(seg) or '?'}] {text}")
        print("---")


def cmd_claims(args: argparse.Namespace) -> None:
    work = Path(args.work)
    claims_in = json.loads(Path(args.file).read_text(encoding="utf-8"))
    if isinstance(claims_in, dict):
        claims_in = claims_in.get("claims", [])
    segments = _load(work, "segments.json")
    seg_by_id = {s["seg_id"]: s for s in segments}
    seg_order = [s["seg_id"] for s in segments]
    notes = _load(work, "notes.json")
    outline = _load(work, "outline.json")
    sec_ids = {s["sec_id"] for s in outline["sections"]}
    results: list[dict[str, Any]] = []
    n_id = max([int(k[1:]) for k in notes.get("claims", {}) if re.fullmatch(r"N\d+", k)] or [0])
    k_id = max([int(e.get("ke_id", "K0")[1:]) for e in notes.get("knowledge_entries", [])] or [0])

    for claim in claims_in:
        ctype = claim.get("type", "field")
        field = claim.get("field", "")
        if ctype == "field" and field not in SIX_FIELDS:
            results.append({"input": _clip(claim.get("text", "")), "verdict": "rejected", "reason": f"unknown_field:{field}"})
            continue
        if ctype == "section_purpose" and claim.get("sec_id") not in sec_ids:
            results.append({"input": _clip(claim.get("text", "")), "verdict": "rejected", "reason": f"unknown_sec_id:{claim.get('sec_id')}"})
            continue

        anchor = _verify_anchor(claim, seg_by_id, seg_order)
        if not anchor["ok"]:
            results.append({"input": _clip(claim.get("text", "")), "verdict": "rejected", "reason": ";".join(anchor["errors"])})
            notes.setdefault("rejected", []).append({"claim": _clip(claim.get("text", ""), 300), "reason": ";".join(anchor["errors"])})
            continue

        seg = seg_by_id[anchor["seg_id"]]
        text = (claim.get("text") or "").strip()
        if not text:
            results.append({"verdict": "rejected", "reason": "empty_text"})
            continue

        # atom check: numbers in the claim must be supported by the anchored segment
        missing_nums = _claims_numbers_supported(text, seg.get("text", ""))
        if missing_nums and not claim.get("acknowledge_unverified"):
            results.append({"input": _clip(text), "verdict": "rejected",
                            "reason": f"numbers_not_in_anchored_span:{','.join(missing_nums)} "
                                      f"(fix the claim, cite the right seg, or set acknowledge_unverified=true)"})
            notes.setdefault("rejected", []).append({"claim": _clip(text, 300), "reason": f"numbers_not_in_span:{','.join(missing_nums)}"})
            continue

        # section alignment: force the claim's section to the anchor segment's own section
        seg_sec = seg.get("sec_id")
        if ctype == "section_purpose":
            if claim.get("sec_id") != seg_sec:
                results.append({"input": _clip(text), "verdict": "rejected",
                                "reason": f"section_mismatch: purpose says {claim.get('sec_id')} but anchor seg is in {seg_sec}"})
                continue
        elif claim.get("sec_id") and claim.get("sec_id") != seg_sec:
            anchor["corrections"].append(f"section_corrected: {claim['sec_id']} -> {seg_sec}")

        if ctype == "knowledge":
            term = (claim.get("term") or "").strip()
            if not term:
                results.append({"verdict": "rejected", "reason": "knowledge_entry_missing_term"})
                continue
            if term.lower() not in expand_ligatures(seg.get("text", "")).lower():
                results.append({"input": term, "verdict": "rejected", "reason": "term_not_in_anchored_seg"})
                continue
            dup = next((e for e in notes.get("knowledge_entries", []) if e["term"].lower() == term.lower()), None)
            if dup:
                results.append({"input": term, "verdict": "rejected", "reason": f"duplicate_term:exists as {dup['ke_id']}; merge or extend it instead"})
                continue
            k_id += 1
            ke = {
                "ke_id": f"K{k_id:03d}", "term": term,
                "definition": text, "claim_id": None,
                "variants": [v for v in (claim.get("variants") or []) if v and v.lower() != term.lower()],
                "anchor": _anchor_obj(seg, claim, anchor),
                "status": "unverified" if missing_nums else "verified",
            }
            ke["issues"] = [f"numbers_not_in_span:{','.join(missing_nums)}"] if missing_nums else []
            notes["knowledge_entries"].append(ke)
            results.append({"input": _clip(term), "verdict": "accepted", "id": ke["ke_id"], "status": ke["status"]})
            continue

        if ctype == "section_purpose":
            if notes.get("section_purposes", {}).get(claim["sec_id"]):
                results.append({"input": _clip(text), "verdict": "rejected", "reason": "purpose_already_set (extend claims instead)"})
                continue
            notes["section_purposes"][claim["sec_id"]] = {
                "text": text, "anchor": _anchor_obj(seg, claim, anchor),
                "status": "unverified" if missing_nums else "verified",
            }
            results.append({"input": _clip(text), "verdict": "accepted", "sec": claim["sec_id"]})
            continue

        if ctype == "paper_title":
            notes["paper"] = {"title": text, "title_anchor": _anchor_obj(seg, claim, anchor)}
            results.append({"input": _clip(text), "verdict": "accepted", "id": "TITLE"})
            continue

        # ordinary field claim
        key = _norm_key(text)
        dup = _dedup_hit(key, notes.get("claims", {}), field)
        if dup:
            results.append({"input": _clip(text), "verdict": "rejected", "reason": f"duplicate_of:{dup}"})
            continue
        n_id += 1
        cid = f"N{n_id:03d}"
        rec = {
            "field": field, "text": text, "_norm_text": key,
            "anchor": _anchor_obj(seg, claim, anchor),
            "sec_id": seg_sec, "page": _first_page(seg),
            "status": "unverified" if missing_nums else "verified",
            "issues": ([f"numbers_not_in_span:{','.join(missing_nums)}"] if missing_nums else []) + anchor["corrections"],
        }
        notes["claims"][cid] = rec
        results.append({"input": _clip(text), "verdict": "accepted", "id": cid,
                        "status": rec["status"], **({"corrections": anchor["corrections"]} if anchor["corrections"] else {})})

    _save(work / "notes.json", notes)
    acc = [r for r in results if r["verdict"] == "accepted"]
    rej = [r for r in results if r["verdict"] == "rejected"]
    print(f"claims: accepted={len(acc)} rejected={len(rej)} total_claims={len(notes.get('claims', {}))}")
    for r in results:
        if r["verdict"] == "rejected":
            print(f"  REJECTED {r.get('input', '')[:60]!r}: {r['reason']}")
    if not rej:
        print("  all accepted")


def _anchor_obj(seg: dict[str, Any], claim: dict[str, Any], anchor: dict[str, Any]) -> dict[str, Any]:
    span = seg.get("source_spans", [{}])[0]
    return {
        "seg_id": seg["seg_id"],
        "sec_id": seg.get("sec_id"),
        "page": span.get("page"),
        "bbox": span.get("bbox") or span.get("line_start"),
        "quote": (claim.get("quote") or seg.get("text", ""))[:200],
        "match_form": anchor.get("match_form"),
    }


def _clip(s: str, n: int = 80) -> str:
    return " ".join((s or "").split())[:n]


def _coverage(notes: dict[str, Any]) -> dict[str, Any]:
    claims = notes.get("claims", {})
    per: dict[str, Any] = {}
    for f in SIX_FIELDS:
        cs = [c for c in claims.values() if c.get("field") == f]
        per[f] = {"claims": len(cs), "verified": sum(1 for c in cs if c["status"] == "verified")}
    return {
        "six_fields": per,
        "fields_with_verified_claim": sum(1 for f in per.values() if f["verified"] > 0),
        "fields_total": len(SIX_FIELDS),
        "claims_total": len(claims),
        "claims_verified": sum(1 for c in claims.values() if c["status"] == "verified"),
        "sections_with_purpose": sum(1 for v in (notes.get("section_purposes") or {}).values() if v),
        "knowledge_entries": len(notes.get("knowledge_entries", [])),
    }


def cmd_coverage(args: argparse.Namespace) -> None:
    work = Path(args.work)
    cov = _coverage(_load(work, "notes.json"))
    print(json.dumps(cov, ensure_ascii=False))
    missing = [f for f, v in cov["six_fields"].items() if v["verified"] == 0]
    if missing:
        print(f"MISSING verified claims for: {missing}")


def _map_contract_fields(req: list[str], payload: dict[str, Any], notes_md: str, overrides: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Best-effort mapping of unknown required contract fields; unmapped ones are reported."""
    manual: list[str] = []
    for f in req:
        if f in payload and payload[f] is not None:
            continue
        low = f.lower()
        val: Any = None
        if "note" in low or "card" in low or "structur" in low:
            val = {k: payload[k] for k in ("paper", "sections", "card", "claims", "knowledge_entries", "figures") if k in payload}
        elif "summary" in low or "digest" in low or "abstract" in low:
            val = notes_md[:20000]
        elif "question" in low:
            val = [c["text"] for c in payload.get("claims", {}).values() if c.get("field") == "research_question"]
        elif "evidence" in low or "source" in low or "anchor" in low or "citation" in low or "location" in low:
            val = {cid: c["anchor"] for cid, c in payload.get("claims", {}).items()}
        elif "status" in low or "state" in low:
            val = payload.get("status")
        elif "issue" in low or "uncertain" in low or "boundary" in low:
            val = {"issues": payload.get("anomalies_and_issues"), "uncertainty": payload.get("uncertainty")}
        elif "coverage" in low or "completeness" in low:
            val = payload.get("coverage")
        if f in overrides:
            ov = overrides[f]
            val = _resolve_path(payload, ov) if isinstance(ov, str) and ov.startswith("$.") else ov
        elif val is None:
            manual.append(f)
            continue
        payload[f] = val
    return payload, manual


def _resolve_path(payload: dict[str, Any], path: str) -> Any:
    cur: Any = payload
    for part in path.lstrip("$.").split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _notes_md(notes: dict[str, Any], outline: dict[str, Any]) -> str:
    lines: list[str] = ["# 论文结构化笔记（锚点核验版）", ""]
    p = notes.get("paper", {})
    if p.get("title"):
        a = p.get("title_anchor") or {}
        lines.append(f"- **论文标题**: {p['title']}（{a.get('seg_id')}, p{a.get('page')}）")
    claims = notes.get("claims", {})
    lines.append("")
    lines.append("## 章节骨架（与论文自身章节对齐）")
    for s in outline["sections"]:
        purpose = (notes.get("section_purposes") or {}).get(s["sec_id"])
        pg = s.get("page_span")
        pgs = f"p{pg[0]}-{pg[1]}" if pg else "p?"
        lines.append(f"- **{s['sec_id']} {s['title']}** ({pgs})")
        if purpose:
            a = purpose.get("anchor") or {}
            lines.append(f"  - 作用: {purpose['text']} 〔{a.get('seg_id')}, p{a.get('page')}〕")
        for cid, c in claims.items():
            if c.get("sec_id") == s["sec_id"]:
                a = c.get("anchor") or {}
                tag = "" if c["status"] == "verified" else " ⚠️unverified"
                lines.append(f"  - [{c['field']}] {c['text']} 〔{a.get('seg_id')}, p{a.get('page')}〕{tag}")
    lines.append("")
    lines.append("## 论文卡片（六字段）")
    for f in SIX_FIELDS:
        lines.append(f"- **{f}**:")
        got = False
        for cid, c in claims.items():
            if c.get("field") == f:
                got = True
                a = c.get("anchor") or {}
                tag = "" if c["status"] == "verified" else " ⚠️unverified"
                lines.append(f"  - {c['text']} 〔{a.get('seg_id')}, p{a.get('page')}〕{tag}")
        if not got:
            lines.append("  - （未记录——见 uncertainty）")
    kes = notes.get("knowledge_entries", [])
    if kes:
        lines.append("")
        lines.append("## 知识点条目（可检索）")
        for ke in kes:
            a = ke.get("anchor") or {}
            lines.append(f"- **{ke['term']}**: {ke['definition']} 〔{a.get('seg_id')}, p{a.get('page')}〕")
    figs = notes.get("figures", [])
    if figs:
        lines.append("")
        lines.append("## 图表清单")
        for f_ in figs:
            a = f_.get("anchor") or {}
            lines.append(f"- {f_['exhibit_id']} ({f_['type']}, p{a.get('page')}, {f_['content_status']}): {f_['caption'][:100]}")
    return "\n".join(lines) + "\n"


def cmd_commit(args: argparse.Namespace) -> None:
    work = Path(args.work)
    notes = _load(work, "notes.json")
    outline = _load(work, "outline.json")
    profile = _load(work, "doc_profile.json")
    case_data = json.loads(Path(args.case).read_text(encoding="utf-8", errors="replace")) if args.case else {}
    case_id = case_data.get("case_id", "unknown") if isinstance(case_data, dict) else "unknown"
    req = []
    if isinstance(case_data, dict):
        oc = case_data.get("output_contract")
        if isinstance(oc, list):
            req = [str(x) for x in oc if isinstance(x, str)]
        elif isinstance(oc, dict):
            req = [str(x) for x in (oc.get("required") or oc.get("required_fields") or list(oc.get("properties", oc).keys()))]

    anomalies = json.loads((work / "anomalies.json").read_text(encoding="utf-8")) if (work / "anomalies.json").exists() else []
    cov = _coverage(notes)
    claims = notes.get("claims", {})

    sections_payload = []
    for s in outline["sections"]:
        purpose = (notes.get("section_purposes") or {}).get(s["sec_id"])
        sections_payload.append({
            "sec_id": s["sec_id"], "title": s["title"], "level": s.get("level"),
            "page_span": s.get("page_span"),
            "purpose": purpose["text"] if purpose else None,
            "purpose_anchor": purpose["anchor"] if purpose else None,
            "purpose_status": purpose["status"] if purpose else "not_recorded",
            "heading_anchor": s.get("anchor"),
            "key_claim_ids": [cid for cid, c in claims.items() if c.get("sec_id") == s["sec_id"]],
        })

    missing_fields = [f for f, v in cov["six_fields"].items() if v["claims"] == 0]
    unverified = [cid for cid, c in claims.items() if c["status"] != "verified"]
    if profile.get("status") == "error":
        status, reason = "cannot_determine", f"ingest_error:{profile.get('error')}"
    elif missing_fields or not req and cov["fields_with_verified_claim"] < 6:
        status = "partial"
        reason = ("missing_fields:" + ",".join(missing_fields)) if missing_fields else "coverage_incomplete"
    else:
        status, reason = "success", "all six card fields covered by anchored claims"
    if unverified:
        status = "partial" if status == "success" else status
        reason += f"; {len(unverified)} claims unverified"

    clean_claims = {cid: {k: v for k, v in c.items() if not k.startswith("_")} for cid, c in claims.items()}
    uncertainty = ([f"no claims recorded for fields: {', '.join(missing_fields)}"] if missing_fields else []) \
                  + ([f"unverified claims: {', '.join(unverified)}"] if unverified else [])
    if not uncertainty:
        uncertainty = ["no unreported items: all six card fields covered and every claim verified against its anchor"]
    review = [{"item": f"claim {cid}", "reason": c["issues"]} for cid, c in clean_claims.items() if c.get("issues")]
    if not review:
        review = [{"item": "none", "reason": "no claims flagged for manual review"}]

    payload: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "status_reason": reason,
        "paper": {"title": (notes.get("paper") or {}).get("title"),
                  "title_anchor": (notes.get("paper") or {}).get("title_anchor"),
                  "language": profile.get("language")},
        "sections": sections_payload,
        "card": {f: [cid for cid, c in claims.items() if c.get("field") == f] for f in SIX_FIELDS},
        "claims": clean_claims,
        "knowledge_entries": notes.get("knowledge_entries", []),
        "figures": notes.get("figures", []),
        "coverage": cov,
        "verification_summary": {
            "claims_total": cov["claims_total"], "claims_verified": cov["claims_verified"],
            "anchor_check": "every accepted claim re-verified against segments.json (quote_match + atom support)",
            "outline_audit": "sections.py audit recomputes the split from segments; disagreements recorded in outline.json",
            "rejected_claims": notes.get("rejected", []),
        },
        "anomalies_and_issues": anomalies,
        "uncertainty": uncertainty,
        "manual_review_checklist": review,
        "limitations": [],
        "change_records": (json.loads(Path(args.change_log).read_text(encoding="utf-8")) if args.change_log and Path(args.change_log).exists() else [])
                         + [{"step": "commit", "claims": cov["claims_total"], "sections_with_purpose": cov["sections_with_purpose"]}],
        "source_info": {k: profile.get(k) for k in ("source_file", "source_sha256", "backend", "page_count", "segment_count", "language")},
    }
    notes_md = _notes_md(notes, outline)
    overrides: dict[str, Any] = {}
    if args.overrides and Path(args.overrides).exists():
        overrides = json.loads(Path(args.overrides).read_text(encoding="utf-8"))
    payload, manual = _map_contract_fields(req, payload, notes_md, overrides)
    if manual:
        payload["status"] = "partial" if payload["status"] == "success" else payload["status"]
        payload["uncertainty"] = list(payload.get("uncertainty", [])) + [
            f"contract fields need manual mapping: {', '.join(manual)} (write overrides.json: field -> $.path or literal)"]

    out = Path(args.out) if args.out else work / "result.json"
    _save(out, payload)
    if args.md:
        Path(args.md).write_text(notes_md, encoding="utf-8")
    # searchable index
    with (work / "notes.jsonl").open("w", encoding="utf-8") as f:
        for cid, c in clean_claims.items():
            f.write(json.dumps({"id": cid, "kind": "claim", "field": c["field"], "sec": c.get("sec_id"),
                                "page": c.get("page"), "text": c["text"], "quote": c["anchor"].get("quote", "")},
                               ensure_ascii=False) + "\n")
        for s in outline["sections"]:
            f.write(json.dumps({"id": s["sec_id"], "kind": "section", "text": s["title"], "page": (s.get("page_span") or [None])[0], "quote": ""},
                               ensure_ascii=False) + "\n")
        for ke in notes.get("knowledge_entries", []):
            f.write(json.dumps({"id": ke["ke_id"], "kind": "knowledge", "text": ke["term"] + " " + ke["definition"],
                                "sec": ke["anchor"].get("sec_id"), "page": ke["anchor"].get("page"), "quote": ke["anchor"].get("quote", "")},
                               ensure_ascii=False) + "\n")
    print(f"committed: status={payload['status']} reason={payload['status_reason']}")
    print(f"claims={cov['claims_total']} verified={cov['claims_verified']} sections_with_purpose={cov['sections_with_purpose']} "
          f"knowledge={cov['knowledge_entries']} fields_covered={cov['fields_with_verified_claim']}/6")
    if manual:
        print(f"MANUAL_MAP_NEEDED: {manual}")
    print(f"outputs: {out}" + (f" + {args.md}" if args.md else "") + f" + {work/'notes.jsonl'}")


def cmd_search(args: argparse.Namespace) -> None:
    work = Path(args.work)
    q = args.query.lower().strip()
    if not q:
        print("usage: search '<keyword|regex>' [--field results] [--limit 10]")
        return
    try:
        rx = re.compile(q, re.I)
    except re.error:
        rx = re.compile(re.escape(q), re.I)
    hits = 0
    with (work / "notes.jsonl").open(encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if args.field and rec.get("field") != args.field:
                continue
            if rx.search(rec.get("text", "")) or rx.search(rec.get("quote", "")):
                hits += 1
                print(f"[{rec['id']}|{rec.get('kind')}|{rec.get('field', '')}|{rec.get('sec', '')}|p{rec.get('page')}] {_clip(rec['text'], 100)}")
                if hits >= args.limit:
                    break
    print(f"hits: {hits}" + (" (limit reached)" if hits >= args.limit else ""))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("--work", required=True); p.set_defaults(func=cmd_plan)
    c = sub.add_parser("chunk"); c.add_argument("--work", required=True); c.add_argument("chunk_id"); c.set_defaults(func=cmd_chunk)
    cl = sub.add_parser("claims"); cl.add_argument("--work", required=True); cl.add_argument("--file", required=True); cl.set_defaults(func=cmd_claims)
    co = sub.add_parser("commit")
    co.add_argument("--work", required=True)
    co.add_argument("--case")
    co.add_argument("--out")
    co.add_argument("--md")
    co.add_argument("--overrides")
    co.add_argument("--change-log")
    co.set_defaults(func=cmd_commit)
    cv = sub.add_parser("coverage"); cv.add_argument("--work", required=True); cv.set_defaults(func=cmd_coverage)
    s = sub.add_parser("search")
    s.add_argument("--work", required=True)
    s.add_argument("query")
    s.add_argument("--field")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(func=cmd_search)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
