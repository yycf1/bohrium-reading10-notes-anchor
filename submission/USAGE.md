# USAGE — lit-notes-anchor

给论文出一份章节对齐、锚点核验、可检索的结构化笔记。

## 依赖与回退

- Python 3.10+（测试于 3.13.2）。优先 `pymupdf`（测试于 1.28.2）；缺失时自动降级 `pypdf` → Poppler `pdftotext`（功能略减：无字号通道，章节检测退到模式法+run-in 法）。
- `tesseract`（可选，仅扫描件 OCR；未装时如实标注不编造）。其余仅标准库。
- 脚本从任意工作目录可运行；路径全部由参数传入。

## 最小调用（示例，输出为示意，非正式案例结果）

```sh
S=/path/to/submission            # 安装后为 /skills/weekly-skill
W=/tmp/notes_work; mkdir -p $W
python "$S/scripts/ingest_notes.py" --input paper.pdf --out $W --result-out $W/result.json
python "$S/scripts/notes_io.py" plan --work $W            # 看章节骨架与阅读顺序
python "$S/scripts/notes_io.py" chunk --work $W 1         # 逐块读文
#   …按 chunk 写 $W/claims.json（格式见 references/notes-schema.md）…
python "$S/scripts/notes_io.py" claims --work $W --file $W/claims.json
python "$S/scripts/notes_io.py" commit --work $W --out $W/result.json --md $W/notes.md
python "$S/scripts/verify_notes.py" $W/result.json --work $W --skill-dir $S
python "$S/scripts/notes_io.py" search --work $W 'attention'   # 复用检索
```

`examples/` 里有最小输入与示意输出（`minimal_example_output.json` 顶部已标注 `"example_only": true`）。

## 输入

PDF / Markdown / TXT / JSON（段落数组或对象）/ DOCX。可加 `--case case.json --task task.md`（自动发现输入、读取页码范围与 `output_contract`）、`--pages 1-8`。中文论文、英文论文、双栏、出版社 run-in 标题（Nature 系）均可；扫描件按异常处置（见下）。

## 输出

| 文件 | 内容 |
|---|---|
| `result.json` | 合同字段 + 章节骨架（含每章 purpose 与 heading 证据锚点）+ 六字段卡片 + claims + 知识点 + 图表清单 + coverage + 拒绝/复核记录 |
| `notes.md` | 人读版：每条笔记后附〔seg_id, 页码〕，unverified 显式标注 ⚠️ |
| `notes.jsonl` | 检索索引（claim/section/knowledge 各一行） |
| work 目录 | segments.json / outline.json（含 disagreements）/ chunks.json / doc_profile.json / notes.json |

## 校验语义

`claims` 阶段：锚点/数值/章节/去重四类硬校验（规则 A1–A7 见 `references/notes-schema.md`），拒绝原因直接回显，修复增量重跑即可。`verify_notes.py`：从 result.json 独立重放全部校验 + 合同完整性 + 六字段覆盖 + 状态诚实 + 包限制（≤50 文件、单文件 ≤500KB、共 ≤2MB、UTF-8）；退出码非 0 表示存在 FAIL。`sections.py audit`：独立重算章节切分并 diff。

## 异常与失败处理

扫描件（无文字层）→ 逐页标记 `missing_text_layer`，OCR 仅在可用时执行，否则留占位并进人工复核清单；加密/权限受限 → `cannot_determine` + 原因，不产出编造内容；双栏错序 → 几何读序还原（拼接段保留双锚点）；图表为图片 → 清单标 `image_only_or_scan_page`，不从图猜数值；超长文 → 按预算优先级处理并在 `limitations` 声明未覆盖范围；非中文论文 → 笔记语言跟随任务、引文保持原文。所有异常集中在 `anomalies_and_issues`，需人工确认项在 `manual_review_checklist`。

## 适用范围与维护

- 适用：期刊/会议/arXiv 论文、技术报告、学位论文的正文+图表题注+参考文献骨架；中文与英文。
- 不适用（会如实报告）：纯图片扫描整本（仅结构层）、需要看图才能得到的数值（标 unverified）。
- 维护：脚本均为单文件标准库+pymupdf，无外部服务。重复运行确定性（同一输入同一输出；`source_info.source_sha256` 可核对）。测试：`verification/test_anomalies.py`（13 项，含六类异常演示与包限制）。
