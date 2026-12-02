"""Reading10 skill verification: the 6 challenge-named anomalies + claim hard-verification +
determinism + package limits. Every check builds its own (clearly synthetic, test-only) material
or uses a real open-access paper from ../reading10-audit; nothing here is a formal case output.

Run:  python verification/test_anomalies.py      (from the reading10 repo root)
Exit 0 only if all checks pass. Results are printed and saved to verification/results.json.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "submission"
PY = sys.executable

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([PY, "-I", "-B", *cmd], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _make_anomaly_pdfs(tmp: Path) -> dict[str, Path]:
    import pymupdf as fitz  # type: ignore
    from PIL import Image, ImageDraw  # type: ignore

    out: dict[str, Path] = {}

    # A1 scan: image-only page (no text layer at all)
    img_path = tmp / "scan.png"
    Image.new("RGB", (500, 700), "white").save(img_path)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(30, 30, 565, 812), filename=str(img_path))
    doc.save(str(tmp / "a1_scan.pdf"))
    out["scan"] = tmp / "a1_scan.pdf"

    # A2 encrypted: password-protected, empty owner password refused
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 80), "1 Introduction", fontsize=13)
    page.insert_text((72, 110), "Encrypted test document.", fontsize=11)
    doc.save(str(tmp / "a2_encrypted.pdf"), encryption=fitz.PDF_ENCRYPT_AES_128, user_pw="secret", owner_pw="owner")
    out["encrypted"] = tmp / "a2_encrypted.pdf"

    # A3 two-column reading order: left column continues onto right column mid-sentence
    # (column detection needs >=2 blocks of >=25 chars on each side of the gutter)
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 80), "1 Introduction", fontsize=13)
    page.insert_text((72, 105), "Sentence one starts in the left column and", fontsize=11)
    page.insert_text((72, 122), "the thought continues on the next column", fontsize=11)
    page.insert_text((320, 105), "in the right column of the same page.", fontsize=11)
    page.insert_text((320, 140), "Right column second paragraph stands alone.", fontsize=11)
    doc.save(str(tmp / "a3_twocol.pdf"))
    out["twocol"] = tmp / "a3_twocol.pdf"

    # A4 image exhibit: formula & table as raster images; only captions carry text
    eq_img = tmp / "eq.png"
    im = Image.new("RGB", (320, 50), "white")
    d = ImageDraw.Draw(im)
    d.text((10, 15), "y = Wx + b", fill="black")
    im.save(eq_img)
    tbl_img = tmp / "tbl.png"
    im = Image.new("RGB", (448, 160), "white")
    d = ImageDraw.Draw(im)
    for r in range(4):
        d.line([(0, r * 40), (448, r * 40)], fill="black")
    d.text((12, 10), "model | acc", fill="black")
    im.save(tbl_img)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 80), "2 Methods", fontsize=13)
    page.insert_text((72, 110), "The mapping is defined by the image-rendered equation below.", fontsize=11)
    page.insert_image(fitz.Rect(100, 140, 420, 190), filename=str(eq_img))
    page.insert_text((480, 170), "(1)", fontsize=11)
    page.insert_text((72, 240), "Table 1: Benchmark results rendered as an embedded raster image.", fontsize=10)
    page.insert_image(fitz.Rect(72, 255, 520, 420), filename=str(tbl_img))
    page.insert_text((72, 460), "The model achieves 92.4% accuracy on the test split.", fontsize=11)
    doc.save(str(tmp / "a4_imgexhibit.pdf"))
    out["imgexhibit"] = tmp / "a4_imgexhibit.pdf"

    # A5 long doc: many sections, to exercise chunking + priority ordering
    doc = fitz.open()
    for i in range(1, 25):
        page = doc.new_page()
        page.insert_text((72, 80), f"{i} Section Number {i}", fontsize=13)
        for j in range(12):
            page.insert_text((72, 110 + j * 18), f"Body sentence {i}-{j} with ordinary content words.", fontsize=11)
    doc.save(str(tmp / "a5_long.pdf"))
    out["long"] = tmp / "a5_long.pdf"

    # A6 non-Chinese task paper: pure English (quotes must stay verbatim English)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 80), "1 Introduction", fontsize=13)
    page.insert_text((72, 110), "The model reaches 77.7 F1 on the benchmark.", fontsize=11)
    doc.save(str(tmp / "a6_en.pdf"))
    out["en"] = tmp / "a6_en.pdf"
    return out


def test_anomalies(tmp: Path, pdfs: dict[str, Path]) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    W = tmp / "w_scan"
    r = _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(pdfs["scan"]), "--out", str(W)])
    doc_profile = json.loads((W / "doc_profile.json").read_text(encoding="utf-8"))
    segs = json.loads((W / "segments.json").read_text(encoding="utf-8"))
    placeholder = [s for s in segs if s.get("text_source") in ("missing_text_layer", "ocr")]
    checks["A1_scan_detected_and_placeholder"] = (
        r.returncode == 0 and doc_profile.get("anomaly_count", 0) >= 1 and bool(placeholder))

    W = tmp / "w_enc"
    r = _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(pdfs["encrypted"]), "--out", str(W),
              "--result-out", str(W / "result.json")])
    prof = json.loads((W / "doc_profile.json").read_text(encoding="utf-8")) if (W / "doc_profile.json").exists() else {}
    res = json.loads((W / "result.json").read_text(encoding="utf-8")) if (W / "result.json").exists() else {}
    checks["A2_encrypted_refused_honestly"] = bool(prof.get("encrypted")) and res.get("status") in ("cannot_determine", "partial")

    W = tmp / "w_twocol"
    r = _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(pdfs["twocol"]), "--out", str(W)])
    segs = json.loads((W / "segments.json").read_text(encoding="utf-8"))
    stitched = [s for s in segs if s.get("stitched")]
    checks["A3_twocol_stitched"] = r.returncode == 0 and bool(stitched) and len(stitched[0]["source_spans"]) >= 1

    W = tmp / "w_img"
    r = _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(pdfs["imgexhibit"]), "--out", str(W)])
    notes = json.loads((W / "notes.json").read_text(encoding="utf-8"))
    figs = notes.get("figures", [])
    fig_status = {f["exhibit_id"]: f["content_status"] for f in figs}
    # Table 1 caption anchors the raster table; the table itself must not be "read" from pixels
    checks["A4_image_exhibit_anchored_not_guessed"] = r.returncode == 0 and any(
        f["type"] == "table" for f in figs) and all(
        v in ("text_available", "image_only_or_scan_page") for v in fig_status.values())

    W = tmp / "w_long"
    r = _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(pdfs["long"]), "--out", str(W)])
    chunks = json.loads((W / "chunks.json").read_text(encoding="utf-8"))
    outline = json.loads((W / "outline.json").read_text(encoding="utf-8"))
    ordered = sorted(chunks, key=lambda c: (c["priority"], c["chunk_id"]))
    checks["A5_long_chunked_with_priority"] = (
        r.returncode == 0 and len(outline["sections"]) >= 25 and len(chunks) >= 20
        and ordered[0]["priority"] <= ordered[-1]["priority"])

    W = tmp / "w_en"
    r = _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(pdfs["en"]), "--out", str(W)])
    claims_file = W / "claims.json"
    claims_file.write_text(json.dumps([
        {"field": "results", "text": "模型达到 77.7 F1", "seg_id": "P002", "quote": "The model reaches 77.7 F1 on the benchmark."},
    ], ensure_ascii=False), encoding="utf-8")
    r2 = _run([str(SKILL / "scripts" / "notes_io.py"), "claims", "--work", str(W), "--file", str(claims_file)])
    notes = json.loads((W / "notes.json").read_text(encoding="utf-8"))
    ok_claims = [c for c in notes["claims"].values() if c["status"] == "verified"]
    checks["A6_nonchinese_quote_verbatim"] = (
        r.returncode == 0 and len(ok_claims) == 1 and "77.7 F1" in ok_claims[0]["anchor"]["quote"])
    return checks


def test_claim_verification(tmp: Path) -> dict[str, bool]:
    """The heart of the skill: hard checks on every claim, plus the honest-unverified path."""
    checks: dict[str, bool] = {}
    W = tmp / "w_claims"
    src = SKILL / "examples" / "minimal_example_input.md"
    r = _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(src), "--out", str(W)])
    if r.returncode != 0:
        return {f"V{i}_setup": False for i in range(1, 8)}

    cf = W / "claims.json"
    cf.write_text(json.dumps([
        # V1: valid claim accepted & verified
        {"field": "results", "text": "TinyNet 达到 91.2% 准确率", "seg_id": "P009",
         "quote": "TinyNet reaches 91.2% accuracy versus the 88.0% baseline"},
        # V2: invented number rejected
        {"field": "results", "text": "TinyNet 达到 95.5% 准确率", "seg_id": "P009",
         "quote": "TinyNet reaches 91.2% accuracy versus the 88.0% baseline"},
        # V3: quote not in claimed seg -> anchor corrected to neighbour if found, else rejected
        {"field": "methods", "text": "学习率 0.001", "seg_id": "P005",
         "quote": "stochastic gradient descent, learning rate 0.001"},
        # V4: duplicate of N001 rejected
        {"field": "results", "text": "TinyNet 达到 91.2% 准确率", "seg_id": "P009",
         "quote": "TinyNet reaches 91.2% accuracy versus the 88.0% baseline"},
        # V5: acknowledge_unverified keeps the claim but marks it unverified
        {"field": "methods", "text": "比基线高约 3.2 个百分点", "seg_id": "P009",
         "quote": "TinyNet reaches 91.2% accuracy versus the 88.0% baseline", "acknowledge_unverified": True},
        # V6: knowledge entry + duplicate term rejection
        {"type": "knowledge", "term": "TinyNet", "text": "双层网络", "seg_id": "P003", "quote": "TinyNet is a two-layer network"},
        {"type": "knowledge", "term": "TinyNet", "text": "重复条目", "seg_id": "P003", "quote": "TinyNet is a two-layer network"},
        # V7: section_purpose anchored to wrong section rejected
        {"type": "section_purpose", "sec_id": "S2", "text": "结果章", "seg_id": "P009",
         "quote": "TinyNet reaches 91.2% accuracy versus the 88.0% baseline"},
    ], ensure_ascii=False), encoding="utf-8")
    r = _run([str(SKILL / "notes" and SKILL / "scripts" / "notes_io.py"), "claims", "--work", str(W), "--file", str(cf)])
    notes = json.loads((W / "notes.json").read_text(encoding="utf-8"))
    claims = notes["claims"]
    texts = {c["text"]: c for c in claims.values()}
    checks["V1_valid_claim_verified"] = any(c["status"] == "verified" and "91.2%" in c["text"] for c in claims.values())
    checks["V2_invented_number_rejected"] = not any("95.5%" in c["text"] for c in claims.values())
    checks["V3_wrong_anchor_corrected"] = any(
        any("anchor_corrected" in i for i in c.get("issues", [])) and "0.001" in c["text"] for c in claims.values())
    checks["V4_duplicate_rejected"] = sum(1 for c in claims.values() if "91.2%" in c["text"]) == 1
    checks["V5_acknowledged_stays_unverified"] = any(
        "3.2" in c["text"] and c["status"] == "unverified" for c in claims.values())
    kes = notes.get("knowledge_entries", [])
    checks["V6_knowledge_dedup"] = len(kes) == 1 and kes[0]["term"] == "TinyNet"
    checks["V7_section_mismatch_rejected"] = not (notes.get("section_purposes") or {}).get("S2")
    # commit + verify round trip on the partial state
    r = _run([str(SKILL / "scripts" / "notes_io.py"), "commit", "--work", str(W), "--out", str(W / "result.json")])
    res = json.loads((W / "result.json").read_text(encoding="utf-8"))
    checks["V8_partial_status_honest"] = res.get("status") == "partial" and any(
        "unverified" in u for u in res.get("uncertainty", []))
    r = _run([str(SKILL / "scripts" / "verify_notes.py"), str(W / "result.json"), "--work", str(W)])
    checks["V9_verifier_catches_partial"] = r.returncode == 1 and "six_fields" in r.stdout
    return checks


def test_determinism_and_package(tmp: Path) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    paper = Path("E:/boer_complet/reading01-benchmark/papers/bert/N19-1423.pdf")
    if not paper.exists():
        return {"R1_deterministic_ingest": None, "P1_package_limits": None}
    import hashlib
    hashes = []
    for i in (1, 2):
        W = tmp / f"w_det{i}"
        _run([str(SKILL / "scripts" / "ingest_notes.py"), "--input", str(paper), "--out", str(W)])
        h = hashlib.sha256()
        for name in ("segments.json", "outline.json", "chunks.json"):
            h.update((W / name).read_bytes())
        hashes.append(h.hexdigest())
    checks["R1_deterministic_ingest"] = hashes[0] == hashes[1]

    files = [p for p in SKILL.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    utf8_ok = True
    for p in files:
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            utf8_ok = False
    checks["P1_package_limits"] = len(files) <= 50 and total <= 2 * 1024 * 1024 and utf8_ok and all(
        p.stat().st_size <= 500 * 1024 for p in files)
    return checks


def main() -> int:
    all_checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="r10test_") as td:
        tmp = Path(td)
        pdfs = _make_anomaly_pdfs(tmp)
        all_checks.update(test_anomalies(tmp, pdfs))
        all_checks.update(test_claim_verification(tmp))
        all_checks.update(test_determinism_and_package(tmp))
    passed = sum(1 for v in all_checks.values() if v is True)
    total = len(all_checks)
    for k, v in all_checks.items():
        print(f"[{'PASS' if v is True else 'FAIL' if v is False else 'SKIP'}] {k}")
    print(f"tests: {passed}/{total} pass")
    (ROOT / "verification" / "results.json").write_text(
        json.dumps({"passed": passed, "total": total, "checks": all_checks}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
