---
name: lit-notes-anchor
description: Section-aligned, anchor-verified structured note-taking for research papers. Turns a real paper (PDF/MD/TXT/JSON/DOCX) into notes whose skeleton follows the paper's own sections, a six-field paper card (research question/data/methods/results/conclusions/limitations), searchable knowledge entries, and figure/table inventory — where every claim is script-verified to quote back to the exact source segment (page/bbox/quote). Use when summarizing papers, writing literature notes or paper cards, extracting knowledge points, building reusable/searchable notes, or auditing whether a summary faithfully matches the source.
---

# 论文结构化笔记：章节对齐 + 锚点回链 + 可检索

把一篇真实论文变成**与章节对应、字段齐备、可继续使用**的笔记。核心约束由脚本硬执行：**没有通过锚点核验的论断进不了笔记**——每条笔记必须引用原文片段（quote），脚本核对引文真实出现在所指标的段落、笔记中的数值必须能在该段落找到、章节归属必须与论文自身骨架一致。绝不输出"一段压缩后的通读摘要"。

## 0. 原则（为什么这样做）

- **脚本做重活，模型做判断**：章节切分、锚点核验、数值核验、去重、检索全部是确定性脚本；模型只负责"读论文、判断哪句话重要、写成笔记"。重复运行结果可复现。
- **状态诚实**：识别不了、找不到支撑、两处冲突，分别如实标注（`unverified` / `rejected` / `uncertainty`），绝不把"无法判断"写成事实。
- **不预制答案**：以下流程只处理运行时下发的真实材料；示例目录中的样例均已标明为示例。

## 1. 按当前案例建立输出（先读合同，先落盘）

先读 `/input/case.json` 与 `/input/task.md`（注意 `output_contract`、任务动词、指定页码/范围），Skill 安装在 `/skills/weekly-skill`（本地运行把 `S` 换成实际目录），中间文件写 `/app/work/notes`，正式产物写 `/app/output/`。`python` 不存在时用 `python3`。优先选已装 pymupdf 的解释器：

```sh
S=/skills/weekly-skill
PY=""; for p in python python3; do "$p" -c "import pymupdf" 2>/dev/null && PY="$p" && break; done
PY=${PY:-$(command -v python3 || command -v python)}
W=/app/work/notes
"$PY" -B "$S/scripts/ingest_notes.py" --case /input/case.json --task /input/task.md --out "$W" --result-out /app/output/result.json
```

一条命令完成：输入发现（PDF/MD/TXT/JSON/DOCX，PDF 按 pymupdf→pypdf→pdftotext 降级）→ 多栏读序还原与跨栏/跨页段落拼接 → **三通道章节检测**（字体法 + 编号/命名模式法 + 出版社 run-in 标题法，含编号连贯性与洪水抑制，分歧全部记录）→ 按章节打包预算内 chunk → 图表清单（带锚点）→ 6 类异常检测 → 立刻写出含全部合同字段与 `case_id` 的骨架 `result.json`（此后每步整体替换）。

## 2. 按论文自身骨架读文并写笔记

```sh
"$PY" -B "$S/scripts/notes_io.py" plan --work "$W"          # 章节清单 + 推荐阅读顺序（预算优先级）
"$PY" -B "$S/scripts/notes_io.py" chunk --work "$W" 1       # 逐 chunk 读原文（每个 1-2KB）
```

读 chunk 后把笔记写为 JSON 数组 `/app/work/notes/claims.json`，然后一次性提交核验：

```sh
"$PY" -B "$S/scripts/notes_io.py" claims --work "$W" --file "$W/claims.json"
```

claim 的六种类型（字段见 `references/notes-schema.md`）：

| 类型 | 必填 | 说明 |
|---|---|---|
| `field`（默认） | `field`(六字段之一), `text`, `seg_id`, `quote` | 论文卡片：research_question / data / methods / results / conclusions / limitations |
| `section_purpose` | `sec_id`, `text`, `seg_id`, `quote` | 该章在论证中的作用（保持章节间承接） |
| `knowledge` | `term`, `text`, `seg_id`, `quote` | 知识点条目：概念/变量/方法，可带 `variants` |
| `paper_title` | `text`, `seg_id`, `quote` | 论文标题 |

六字段最低内容清单（A/B 实测中基线容易补齐、脚本没法替你判断的部分，逐项自查）：
- `data`：数据/样本的**规模数字**（句对数、样本数、覆盖区域尺寸、类别数）。
- `methods`：**让结论成立的前提条件**逐项记录——优化器与关键超参、训练时长/硬件、语料构成（各部分词数）。
- `results`：主要数值结果按原文量纲逐条记，不要只写"显著提升"。
- `limitations`：论文没有专节时，从 Discussion/Conclusion 的让步与展望句取锚点，并如实标注"论文未单列限制"。
- 数字一律用**原文数字形态**（`4.5 million` 不改写成"450 万"，`11` 不写成"十一"），否则数值核验会拒绝。

硬规则（脚本逐条执行，写前自查）：
1. `quote` 必须**逐字**来自 `seg_id` 指向的段落（连字/换行连字符归一后匹配；chunk 输出里每段前有 `[seg_id|kind|sec|page]` 可直接抄）。
2. `text`（笔记文字）里出现的每个数字/百分比/科学计数法，必须能在该锚点段落里找到——**编造或记错的数值会被直接拒绝**。确实要写推算值时拆成两条各带锚点的 claim，或显式 `"acknowledge_unverified": true`（将以 `unverified` 状态入库并列入人工复核）。
3. 章节归属以锚点段落的实际章节为准，声明不一致会被自动纠正并记录。
4. 同字段近似重复的 claim 会被拒绝（去重由脚本执行）。
5. `task.md` 有指定范围（页码/章节）时只在该范围内取锚点；笔记语言跟随任务语言，`quote` 一律保留原文语言原文。

被拒绝的 claim 会给出原因，修复后把增量写进 `claims.json` 重跑 `claims` 即可（幂等，重复提交会去重）。

## 3. 交付与独立复核

```sh
"$PY" -B "$S/scripts/notes_io.py" commit --work "$W" --case /input/case.json \
    --out /app/output/result.json --md /app/output/notes.md --change-log "$W/change_log.json"
"$PY" -B "$S/scripts/verify_notes.py" /app/output/result.json --work "$W" \
    --case /input/case.json --skill-dir "$S"
"$PY" -B "$S/scripts/notes_io.py" search --work "$W" '关键词'   # 可检索、可继续加工
```

- `commit` 产出：`result.json`（合同字段 + 章节骨架 + 六字段卡片 + 全部 claim + 知识点 + 图表清单 + coverage + 拒绝记录）、`notes.md`（人读版，每条带〔seg_id, 页码〕）、`notes.jsonl`（检索索引）。若输出 `MANUAL_MAP_NEEDED`，按提示写 `overrides.json`（字段 → `$.path` 或字面值）再 commit。
- `verify_notes.py` **从 result.json 出发从头重验**（不信任中间状态）：锚点逐条回放、数值支撑、章节与骨架一致、六字段覆盖、状态诚实、包限制。结束前必须跑到无 FAIL。
- 独立复核章节切分：`"$PY" -B "$S/scripts/sections.py" audit --work "$W"`（从 segments 重算骨架并对比）。

## 4. 六类异常的处置（题面点名，每类都有检测→处置→留痕）

1. **扫描件/无文字层**：ingest 检出 `missing_text_layer`（逐页字符数+图像覆盖率），已装 tesseract 才 OCR 并标 `text_source: ocr`；不可用时保留占位段，**不编造文本**，相关页进 `manual_review`；笔记对这些页只能引用题注等有文字的部分。
2. **加密或权限受限**：打不开/需密码 → `status: cannot_determine`，`status_reason: pdf_password_protected`，如实报告可人工接管位置，不产出编造笔记。
3. **双栏错序**：读序由页面几何还原（列检测+跨栏拼接），chunk 按真实读序供给；拼接段保留双锚点。
4. **图表公式缺失/图片型**：图表清单给每件展品锚点（题注所在页/bbox）；图片型展品标 `content_status: image_only_or_scan_page`——**不从图里猜数值**，关于图表内容的 claim 只能锚定题注文字，需数值时标 `unverified` 待人工。
5. **超长文**：chunk 按预算优先级排序（摘要/结果/方法在前，参考文献最后）；时间不够时按优先级处理并在 `limitations` 写明未覆盖章节（诚实部分交付）。
6. **非中文论文**：语言画像自动检出；笔记语言跟随任务（默认中文），`quote` 保持原文逐字；混排段（代码/拉丁名/专有名词）保持原样并在 claim 上注明。

## 5. 预算与自查

64 次请求 / 900 秒 / 单次 16,384 tokens：标准全流程 ingest(1) + plan(1) + chunk(3-8) + claims(1-3) + commit(1) + verify(1) ≈ 8-15 次调用。先保证骨架 result.json 落盘，再逐步填充；六字段每字段至少 1 条 verified claim 才算"成功"。字段字典、锚点格式与校验规则详见 `references/notes-schema.md` 与 `USAGE.md`；最小可跑示例见 `examples/`（标明为示例）。
