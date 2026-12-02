"""Ingest a scientific paper into a section-aligned, anchor-complete notes workspace.

One command: reads case.json/task.md + material (PDF/MD/TXT/JSON/DOCX), extracts stitched
segments (multi-column reading order, cross-page paragraph stitching, anomaly detection),
builds the paper's own section outline, packs per-section note chunks with a budget priority,
inventories figures/tables/equations, and writes an early contract-compliant skeleton
result.json so partial state survives any timeout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pdf_extract import CAPTION_FIG_RE, CAPTION_TAB_RE, extract_pdf
from sections import FRONT_SEC_ID, REF_SEC_ID, build_outline
from textnorm import detect_language_profile, normalize_whitespace, split_sentences

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SIX_FIELDS = ["research_question", "data", "methods", "results", "conclusions", "limitations"]

# Where each card field is most likely discussed: used only for chunk priority, never to guess content.
FIELD_HINTS = {
    "research_question": ["introduction", "abstract", "引言", "摘要", "motivation", "problem"],
    "data": ["data", "dataset", "corpus", "数据", "材料", "materials"],
    "methods": ["method", "model", "approach", "方法", "algorithm", "setup", "实验设置"],
    "results": ["result", "experiment", "evaluation", "结果", "实验", "performance"],
    "conclusions": ["conclusion", "discussion", "结论", "总结", "summary"],
    "limitations": ["limitation", "future", "discussion", "局限", "不足", "展望"],
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_contract_fields(case_data: dict[str, Any] | None) -> list[str]:
    if not isinstance(case_data, dict):
        return []
    oc = case_data.get("output_contract")
    if isinstance(oc, list):
        return [str(x) for x in oc if isinstance(x, str)]
    if isinstance(oc, dict):
        if isinstance(oc.get("required"), list):
            return [str(x) for x in oc["required"]]
        if isinstance(oc.get("required_fields"), list):
            return [str(x) for x in oc["required_fields"]]
        if isinstance(oc.get("properties"), dict):
            return list(oc["properties"].keys())
        return [k for k in oc.keys() if k not in ("type", "title", "description", "additionalProperties")]
    return []


def _extract_text_or_md(path: Path) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    had_decode_err = False
    try:
        raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raw = raw_bytes.decode("utf-8", errors="replace")
        had_decode_err = True
    lines = raw.splitlines()
    segments: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    current_section = "Front Matter"
    in_refs = False
    buf: list[str] = []
    buf_start = 1
    seg_idx = 0

    def flush(end_line: int) -> None:
        nonlocal seg_idx, current_section, in_refs, buf
        if not buf:
            return
        raw_blk = "\n".join(buf).strip()
        buf = []
        if not raw_blk:
            return
        clean = normalize_whitespace(raw_blk)
        m_h = re.match(r"^(#{1,6})\s+(.+)$", raw_blk)
        if m_h:
            level = len(m_h.group(1))
            htext = normalize_whitespace(m_h.group(2))
            kind = "title" if (level == 1 and seg_idx == 0) else "heading"
            current_section = htext[:100]
            if re.match(r"^(?:\d+\.?\s*)?(?:References|Bibliography|参考文献)\s*$", htext, re.I):
                in_refs = True
            seg_idx += 1
            segments.append({
                "seg_id": f"{'TITLE' if kind == 'title' else 'H'}{seg_idx:03d}",
                "kind": kind,
                "section": current_section,
                "raw_text": raw_blk,
                "text": htext,
                "source_spans": [{"line_start": buf_start, "line_end": end_line}],
                "text_source": "text_file",
                "stitched": False,
            })
            return
        if CAPTION_FIG_RE.match(clean):
            kind, pref = "figure_caption", "FIGCAP"
        elif CAPTION_TAB_RE.match(clean):
            kind, pref = "table_caption", "TABCAP"
        elif in_refs:
            kind, pref = "reference", "REF"
        else:
            kind, pref = "paragraph", "P"
        seg_idx += 1
        segments.append({
            "seg_id": f"{pref}{seg_idx:03d}",
            "kind": kind,
            "section": current_section,
            "raw_text": raw_blk,
            "text": clean,
            "source_spans": [{"line_start": buf_start, "line_end": end_line}],
            "text_source": "text_file",
            "stitched": False,
        })

    for idx, line in enumerate(lines, start=1):
        if not line.strip():
            flush(idx - 1)
            buf_start = idx + 1
        elif re.match(r"^#{1,6}\s+", line):
            flush(idx - 1)
            buf_start = idx
            buf = [line]
            flush(idx)
            buf_start = idx + 1
        else:
            if not buf:
                buf_start = idx
            buf.append(line)
    flush(len(lines))

    for seg in segments:
        seg["sentences"] = split_sentences(seg["text"])
        seg["sentence_count"] = len(seg["sentences"])
        seg["language_profile"] = detect_language_profile(seg["text"])
    if had_decode_err:
        anomalies.append({"category": "decode_error", "reason": "utf8_decode_error",
                          "disposition": "Decoded with replacement characters."})
    return {"backend": "text_md", "status": "ok", "page_count": 0, "pages_processed": [],
            "segments": segments, "anomalies": anomalies, "stripped_headers_footers": []}


def _extract_json_paragraphs(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    items = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for key in ("paragraphs", "segments", "blocks", "sections", "items", "body"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
    segments: list[dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        if isinstance(item, str):
            seg_id, txt, kind, sec = f"P{idx:03d}", item, "paragraph", "Document"
            loc = {"index": idx}
        elif isinstance(item, dict):
            seg_id = str(item.get("paragraph_id") or item.get("seg_id") or item.get("id") or f"P{idx:03d}")
            txt = str(item.get("text") or item.get("content") or item.get("source_text") or "")
            kind = str(item.get("kind") or item.get("type") or "paragraph")
            sec = str(item.get("section") or "Document")
            loc = {k: item[k] for k in ("page", "paragraph_id", "id", "section", "bbox") if k in item} or {"index": idx}
        else:
            continue
        clean = normalize_whitespace(txt)
        if not clean:
            continue
        segments.append({
            "seg_id": seg_id, "kind": kind, "section": sec, "raw_text": txt, "text": clean,
            "sentences": split_sentences(clean), "sentence_count": len(split_sentences(clean)),
            "source_spans": [loc], "text_source": "json_input", "stitched": False,
            "language_profile": detect_language_profile(clean),
        })
    return {"backend": "json", "status": "ok", "page_count": 0, "pages_processed": [],
            "segments": segments, "anomalies": [], "stripped_headers_footers": []}


def _extract_docx(path: Path) -> dict[str, Any]:
    segments: list[dict[str, Any]] = []
    texts: list[tuple[str, str]] = []
    try:
        import docx  # type: ignore

        d = docx.Document(str(path))
        for p in d.paragraphs:
            if p.text.strip():
                style = (p.style.name or "").lower() if p.style else ""
                texts.append(("heading" if "heading" in style or "title" in style else "paragraph", p.text.strip()))
        for t in d.tables:
            for r_idx, row in enumerate(t.rows):
                rtext = " | ".join(normalize_whitespace(c.text) for c in row.cells)
                if rtext.strip(" |"):
                    texts.append(("table_header" if r_idx == 0 else "table_row", rtext))
        backend = "python-docx"
    except Exception:
        with zipfile.ZipFile(str(path)) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        for p in root.findall(".//w:p", ns):
            t = "".join(n.text or "" for n in p.findall(".//w:t", ns)).strip()
            if t:
                texts.append(("paragraph", t))
        backend = "docx_xml_fallback"
    current_sec = "Document"
    for idx, (kind, txt) in enumerate(texts, start=1):
        clean = normalize_whitespace(txt)
        if kind == "heading":
            current_sec = clean[:100]
        segments.append({
            "seg_id": f"{'H' if kind == 'heading' else 'P'}{idx:03d}", "kind": kind, "section": current_sec,
            "raw_text": txt, "text": clean, "sentences": split_sentences(clean),
            "sentence_count": len(split_sentences(clean)), "source_spans": [{"paragraph_index": idx}],
            "text_source": backend, "stitched": False, "language_profile": detect_language_profile(clean),
        })
    return {"backend": backend, "status": "ok", "page_count": 0, "pages_processed": [],
            "segments": segments, "anomalies": [], "stripped_headers_footers": []}


def _discover_inputs(case_path: Path | None, explicit_input: str | None) -> list[Path]:
    sources: list[Path] = []
    if explicit_input:
        sources.append(Path(explicit_input))
    if case_path and case_path.exists():
        base = case_path.parent
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            case_data = {}
        if isinstance(case_data, dict):
            for key in ("input_file", "document", "pdf", "paper", "source_file", "files", "materials", "input_files"):
                val = case_data.get(key)
                if isinstance(val, str):
                    p = (base / val) if not Path(val).is_absolute() else Path(val)
                    if p.exists() and p not in sources:
                        sources.append(p)
                elif isinstance(val, list):
                    for item in val:
                        f = item.get("path") or item.get("file") if isinstance(item, dict) else item
                        if isinstance(f, str):
                            p = (base / f) if not Path(f).is_absolute() else Path(f)
                            if p.exists() and p not in sources:
                                sources.append(p)
        if not sources:
            for p in sorted(base.iterdir()):
                if p.is_file() and p.name not in ("case.json", "task.md", "result.json") and p.suffix.lower() in (".pdf", ".md", ".txt", ".docx", ".json"):
                    sources.append(p)
    return sources


def _figures_inventory(segments: list[dict[str, Any]], anomalies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Inventory figures/tables with anchors; image-only exhibits get status=image_only (no guessed content)."""
    figs: list[dict[str, Any]] = []
    for seg in segments:
        kind = seg.get("kind", "")
        if kind not in ("figure_caption", "table_caption"):
            continue
        m = re.match(r"^(?:Fig(?:ure)?\.?|Tab(?:le)?\.?|图|表)\s*([A-Za-z0-9]+)", seg["text"], re.I)
        fig_id = f"{'F' if 'fig' in kind else 'T'}{m.group(1) if m else seg['seg_id']}"
        span = seg.get("source_spans", [{}])[0]
        figs.append({
            "exhibit_id": fig_id,
            "type": "figure" if "fig" in kind else "table",
            "caption": seg["text"][:300],
            "anchor": {"seg_id": seg["seg_id"], "page": span.get("page"), "bbox": span.get("bbox"),
                       "line": span.get("line_start"), "quote": seg["text"][:120]},
            "content_status": "text_available",
            "notes_claim_ids": [],
        })
    for anom in anomalies:
        if anom.get("category") in ("missing_text_layer", "image_only_exhibit"):
            pg = anom.get("page")
            for f in figs:
                if pg and f["anchor"].get("page") == pg:
                    f["content_status"] = "image_only_or_scan_page"
    return figs


def _section_priority(outline: dict[str, Any]) -> dict[str, int]:
    """Budget priority: sections likely to cover the six card fields come first; references last."""
    prio: dict[str, int] = {}
    for sec in outline["sections"]:
        sid, title, kind = sec["sec_id"], sec["title"].lower(), sec["kind"]
        if kind == "front":
            prio[sid] = 1
        elif kind == "references":
            prio[sid] = 9
        else:
            hits = sum(1 for hints in FIELD_HINTS.values() for h in hints if h in title)
            prio[sid] = 3 if hits else 5
    return prio


def _build_chunks(segments: list[dict[str, Any]], priority: dict[str, int], max_words: int = 1100) -> list[dict[str, Any]]:
    """Chunk by section (priority order), never mixing sections; long sections split into parts."""
    order = sorted({s.get("sec_id", FRONT_SEC_ID) for s in segments}, key=lambda sid: (priority.get(sid, 5), sid))
    chunks: list[dict[str, Any]] = []
    for sid in order:
        secs = [s for s in segments if s.get("sec_id", FRONT_SEC_ID) == sid and s.get("kind") != "reference"]
        part, words = [], 0

        def wlen(seg: dict[str, Any]) -> int:
            txt = seg.get("text", "")
            return max(5, len(re.findall(r"[A-Za-z0-9]+", txt)) + len(re.findall(r"[\u4e00-\u9fff]", txt)) // 2)

        for seg in secs:
            w = wlen(seg)
            if part and words + w > max_words:
                chunks.append({"chunk_id": len(chunks) + 1, "sec_id": sid, "priority": priority.get(sid, 5),
                               "seg_ids": [s["seg_id"] for s in part], "approx_words": words})
                part, words = [], 0
            part.append(seg)
            words += w
        if part:
            chunks.append({"chunk_id": len(chunks) + 1, "sec_id": sid, "priority": priority.get(sid, 5),
                           "seg_ids": [s["seg_id"] for s in part], "approx_words": words})
    return chunks


def _doc_language(segments: list[dict[str, Any]]) -> str:
    """Dominant language of the body (reference entries are usually English even in Chinese papers)."""
    zh = en = 0
    for s in segments:
        if s.get("in_references") or s.get("sec_id") == REF_SEC_ID or s.get("kind") == "reference":
            continue
        t = s.get("text", "")
        zh += len(re.findall(r"[\u4e00-\u9fff]", t))
        en += len(re.findall(r"[A-Za-z]", t))
    return "zh" if zh > en else "en"


def _write_skeleton_result(result_path: Path, case_data: dict[str, Any] | None,
                           source_meta: dict[str, Any], anomalies: list[dict[str, Any]],
                           outline: dict[str, Any]) -> None:
    result_path.parent.mkdir(parents=True, exist_ok=True)
    case_id = case_data.get("case_id", "unknown") if isinstance(case_data, dict) else "unknown"
    req = extract_contract_fields(case_data)
    payload: dict[str, Any] = {
        "case_id": case_id,
        "status": "partial",
        "status_reason": "Ingestion and section split done; note extraction pending.",
        "paper": {"title": None, "title_anchor": None, "language": source_meta.get("language")},
        "sections": [
            {"sec_id": s["sec_id"], "title": s["title"], "page_span": s.get("page_span"),
             "purpose": None, "purpose_anchor": None, "key_claim_ids": []}
            for s in outline["sections"]
        ],
        "card": {f: [] for f in SIX_FIELDS},
        "claims": {},
        "knowledge_entries": [],
        "figures": [],
        "coverage": {"fields_with_verified_claim": 0, "six_fields_total": len(SIX_FIELDS)},
        "anomalies_and_issues": anomalies,
        "uncertainty": ["Note extraction not yet run; only ingestion skeleton is present."],
        "manual_review_checklist": [],
        "limitations": ["Partial skeleton written early per Harbor runtime contract."],
        "change_records": [{"step": "ingest", "note": f"{source_meta.get('segment_count', 0)} segments, {len(outline['sections'])} sections."}],
        "verification_summary": {"status": "pending"},
    }
    for f in req:
        if f not in payload:
            payload[f] = None
    tmp = result_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(result_path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Ingest paper into section-aligned notes workspace.")
    ap.add_argument("--input", help="Source document (PDF/MD/TXT/JSON/DOCX). Auto-discovered from --case dir.")
    ap.add_argument("--case", help="Path to case.json (e.g. /input/case.json).")
    ap.add_argument("--task", help="Path to task.md (e.g. /input/task.md).")
    ap.add_argument("--pages", help="PDF page range, e.g. '1-8'. Read from case.json 'pages' if omitted.")
    ap.add_argument("--ocr-lang", default="eng+chi_sim")
    ap.add_argument("--chunk-words", type=int, default=1100)
    ap.add_argument("--out", required=True, help="Work directory.")
    ap.add_argument("--result-out", help="Optional early skeleton result.json path (e.g. /app/output/result.json).")
    args = ap.parse_args()

    work_dir = Path(args.out)
    work_dir.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case) if args.case else None
    case_data: dict[str, Any] | None = {}
    if case_path and case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            case_data = {}
    task_text = ""
    task_path = Path(args.task) if args.task else (case_path.parent / "task.md" if case_path else None)
    if task_path and task_path.exists():
        task_text = task_path.read_text(encoding="utf-8", errors="replace")[:6000]
    (work_dir / "task_snapshot.txt").write_text(task_text, encoding="utf-8")

    pages = args.pages
    if not pages and isinstance(case_data, dict):
        pv = case_data.get("pages") or case_data.get("page_range")
        if isinstance(pv, list) and pv:
            pages = f"{pv[0]}-{pv[-1]}"
        elif isinstance(pv, str):
            pages = pv

    sources = _discover_inputs(case_path, args.input)
    if not sources:
        print("ERROR: no input document found (use --input or place the file next to case.json).")
        return 2
    src = sources[0]

    if src.suffix.lower() == ".pdf":
        extracted = extract_pdf(src, pages, work_dir=work_dir, ocr_lang=args.ocr_lang)
    elif src.suffix.lower() in (".md", ".txt"):
        extracted = _extract_text_or_md(src)
    elif src.suffix.lower() == ".json":
        extracted = _extract_json_paragraphs(src)
    elif src.suffix.lower() == ".docx":
        extracted = _extract_docx(src)
    else:
        print(f"ERROR: unsupported file type {src.suffix}")
        return 2

    for seg in extracted["segments"]:
        if "sentences" not in seg:
            seg["sentences"] = split_sentences(seg["text"])
            seg["sentence_count"] = len(seg["sentences"])
        if "language_profile" not in seg:
            seg["language_profile"] = detect_language_profile(seg["text"])

    segments = extracted["segments"]
    anomalies = extracted.get("anomalies", [])
    (work_dir / "segments.json").write_text(json.dumps(segments, ensure_ascii=False, indent=1), encoding="utf-8")

    outline = build_outline(segments)
    (work_dir / "outline.json").write_text(json.dumps(outline, ensure_ascii=False, indent=1), encoding="utf-8")
    (work_dir / "segments.json").write_text(json.dumps(segments, ensure_ascii=False, indent=1), encoding="utf-8")

    priority = _section_priority(outline)
    chunks = _build_chunks(segments, priority, max_words=args.chunk_words)
    (work_dir / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8")

    figures = _figures_inventory(segments, anomalies)
    doc_lang = _doc_language(segments)
    encrypted = extracted.get("status") == "error" and "encrypted" in str(extracted.get("error", ""))
    profile = {
        "source_file": src.name,
        "source_sha256": sha256_file(src),
        "backend": extracted.get("backend"),
        "status": extracted.get("status"),
        "error": extracted.get("error"),
        "encrypted": encrypted,
        "page_count": extracted.get("page_count"),
        "pages_processed": extracted.get("pages_processed"),
        "segment_count": len(segments),
        "stitched_paragraphs": sum(1 for s in segments if s.get("stitched")),
        "stripped_headers_footers_count": len(extracted.get("stripped_headers_footers", [])),
        "language": doc_lang,
        "figures_tables": len(figures),
        "anomaly_count": len(anomalies),
        "sections": len(outline["sections"]),
        "outline_confidence": outline["confidence"],
        "task_language_hint": "zh" if re.search(r"[\u4e00-\u9fff]", task_text[:2000]) else ("en" if task_text.strip() else None),
    }
    (work_dir / "doc_profile.json").write_text(json.dumps(profile, ensure_ascii=False, indent=1), encoding="utf-8")

    # fresh empty notes state
    (work_dir / "notes.json").write_text(json.dumps({
        "paper": {"title": None, "title_anchor": None},
        "section_purposes": {s["sec_id"]: None for s in outline["sections"]},
        "claims": {},
        "knowledge_entries": [],
        "figures": figures,
        "rejected": [],
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    if args.result_out:
        _write_skeleton_result(Path(args.result_out), case_data, profile, anomalies, outline)

    # compact stdout summary (few KB max)
    print(f"backend={profile['backend']} status={profile['status']} pages={profile['page_count']} segs={len(segments)} lang={doc_lang}")
    print(f"outline: {len(outline['sections'])} sections confidence={outline['confidence']} | figures/tables: {len(figures)} | anomalies: {len(anomalies)}")
    for s in outline["sections"]:
        pg = s.get("page_span")
        pgs = f"p{pg[0]}-{pg[1]}" if pg else "p?"
        print(f"  {s['sec_id']:<8} {pgs:<8} {s['word_count']:>5}w  {s['title'][:58]}")
    print(f"chunks: {len(chunks)} (priority order) | next: notes_io.py plan {work_dir}")
    if anomalies:
        cats: dict[str, int] = {}
        for a in anomalies:
            cats[a.get("category", "?")] = cats.get(a.get("category", "?"), 0) + 1
        print(f"anomaly categories: {cats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
