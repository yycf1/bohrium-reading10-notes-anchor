"""Independent final audit of a structured-notes result.json against the source segments.

Re-verifies from scratch (never trusting intermediate notes.json state):
  anchors resolve & quotes match | claim numbers supported | section labels valid |
  outline heading anchors resolve | output_contract fields filled | six-field coverage |
  status honesty | package limits (50 files / 500KB / 2MB, UTF-8).
Exit code 0 only if no FAIL-level rule breaks.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from textnorm import quote_match
from notes_io import SIX_FIELDS, _claims_numbers_supported
from ingest_notes import extract_contract_fields

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def audit(result_path: Path, work_dir: Path, skill_dir: Path | None) -> dict[str, Any]:
    res = json.loads(result_path.read_text(encoding="utf-8"))
    segments = json.loads((work_dir / "segments.json").read_text(encoding="utf-8"))
    outline = json.loads((work_dir / "outline.json").read_text(encoding="utf-8"))
    seg_by_id = {s["seg_id"]: s for s in segments}
    sec_ids = {s["sec_id"] for s in outline["sections"]}
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str = "", level: str = "FAIL") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail, "level": level if not ok else "PASS"})

    # 1. case_id + contract
    add("case_id_present", bool(res.get("case_id")) and res.get("case_id") != "unknown", str(res.get("case_id")))
    req = []
    oc = res.get("_output_contract")  # optional: verifier can take contract from case.json instead
    empty_req = [f for f in (oc or []) if res.get(f) in (None, "", [], {})]
    add("contract_fields_filled", not empty_req, f"empty: {empty_req}" if empty_req else "all filled")

    # 2. status honesty
    status = res.get("status")
    add("status_known", status in ("success", "partial", "cannot_determine", "refused"), str(status))
    unverified = [cid for cid, c in (res.get("claims") or {}).items() if c.get("status") != "verified"]
    if status == "success" and unverified:
        add("status_honesty", False, f"status=success but {len(unverified)} unverified claims", level="WARN")

    # 3. anchors: every claim must resolve and its quote must match the anchored segment
    claims = res.get("claims") or {}
    anchor_ok = anchor_tot = 0
    bad_anchors: list[str] = []
    for cid, c in claims.items():
        a = c.get("anchor") or {}
        seg = seg_by_id.get(a.get("seg_id", ""))
        anchor_tot += 1
        if not seg:
            bad_anchors.append(f"{cid}:unknown_seg:{a.get('seg_id')}")
            continue
        form = quote_match(a.get("quote", ""), seg.get("text", ""))
        if not form:
            bad_anchors.append(f"{cid}:quote_mismatch@{a.get('seg_id')}")
            continue
        if a.get("sec_id") and a["sec_id"] != seg.get("sec_id"):
            bad_anchors.append(f"{cid}:sec_mismatch:{a['sec_id']}!={seg.get('sec_id')}")
            continue
        anchor_ok += 1
    add("claim_anchors_resolve", anchor_ok == anchor_tot and anchor_tot > 0,
        f"{anchor_ok}/{anchor_tot}" + (f"; bad: {bad_anchors[:5]}" if bad_anchors else ""))

    # 4. numbers in claims supported by anchored span
    num_bad: list[str] = []
    for cid, c in claims.items():
        a = c.get("anchor") or {}
        seg = seg_by_id.get(a.get("seg_id", ""))
        if not seg:
            continue
        miss = _claims_numbers_supported(c.get("text", ""), seg.get("text", ""))
        if miss:
            num_bad.append(f"{cid}:{','.join(miss)}")
    add("claim_numbers_supported", not num_bad, f"{len(claims) - len(num_bad)}/{len(claims)}" + (f"; bad: {num_bad[:5]}" if num_bad else ""))

    # 5. section payload aligns with independently rebuilt outline titles
    res_secs = [s.get("title") for s in (res.get("sections") or [])]
    out_secs = [s.get("title") for s in outline["sections"]]
    add("sections_align_with_outline", res_secs == out_secs, f"{len(res_secs)} vs {len(out_secs)} sections")

    # 6. outline heading anchors resolve
    head_ok = head_tot = 0
    for s in outline["sections"]:
        a = s.get("anchor")
        if not a:
            continue
        head_tot += 1
        seg = seg_by_id.get(a.get("seg_id", ""))
        if seg and quote_match(a.get("quote", ""), seg.get("text", "")):
            head_ok += 1
    add("outline_heading_anchors", head_ok == head_tot and head_tot > 0, f"{head_ok}/{head_tot}")

    # 7. six-field coverage
    card = res.get("card") or {}
    covered = [f for f in SIX_FIELDS if card.get(f)]
    add("six_fields_covered", len(covered) == len(SIX_FIELDS),
        f"{len(covered)}/6 covered: {covered}" + (f"; missing: {[f for f in SIX_FIELDS if f not in covered]}" if len(covered) < 6 else ""))

    # 8. not a blob: claims are individually anchored entries, sections present
    add("structured_not_blob", len(res_secs) >= 2 and len(claims) >= 6, f"{len(res_secs)} sections, {len(claims)} claims")

    # 9. package limits
    if skill_dir and skill_dir.exists():
        files = [p for p in skill_dir.rglob("*") if p.is_file()]
        total = sum(p.stat().st_size for p in files)
        too_big = [str(p.relative_to(skill_dir)) for p in files if p.stat().st_size > 500 * 1024]
        utf8_bad = []
        for p in files:
            try:
                p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                utf8_bad.append(str(p.relative_to(skill_dir)))
        add("package_limits", len(files) <= 50 and not too_big and total <= 2 * 1024 * 1024 and not utf8_bad,
            f"{len(files)} files, {total / 1024:.0f}KB" + (f"; oversize: {too_big}" if too_big else "") + (f"; non-utf8: {utf8_bad}" if utf8_bad else ""))

    return {"checks": checks, "all_pass": all(c["ok"] for c in checks),
            "warn_only": all(c["ok"] or c["level"] == "WARN" for c in checks)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("result", help="path to result.json (or case.json for contract, via --case)")
    ap.add_argument("--work", required=True, help="notes work dir containing segments.json/outline.json")
    ap.add_argument("--case", help="optional case.json to check output_contract fields")
    ap.add_argument("--skill-dir", help="optional skill dir to check package limits")
    args = ap.parse_args()
    case_data = None
    if args.case and Path(args.case).exists():
        case_data = json.loads(Path(args.case).read_text(encoding="utf-8", errors="replace"))
    # verifier entry keeps the same CLI as reading03: case first, result second
    result_path = Path(args.result)
    if not result_path.exists():
        print(f"ERROR: result file not found: {result_path}")
        return 2
    res = json.loads(result_path.read_text(encoding="utf-8"))
    if case_data and "output_contract" not in res:
        res["_output_contract"] = extract_contract_fields(case_data)
    tmp = result_path.with_suffix(".audit_tmp.json")
    tmp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    report = audit(tmp, Path(args.work), Path(args.skill_dir) if args.skill_dir else None)
    tmp.unlink()
    fails = 0
    for c in report["checks"]:
        mark = "PASS" if c["ok"] else c["level"]
        if not c["ok"] and c["level"] == "FAIL":
            fails += 1
        print(f"[{mark:<4}] {c['check']}: {c['detail']}")
    print(f"audit: {'ALL PASS' if report['all_pass'] else ('PASS WITH WARNINGS' if report['warn_only'] else f'{fails} FAILURES')}")
    return 0 if report["all_pass"] or report["warn_only"] else 1


if __name__ == "__main__":
    sys.exit(main())
