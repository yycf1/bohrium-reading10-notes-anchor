# 笔记模式与锚点格式（字段字典）

## 术语

| 概念 | 定义 |
|---|---|
| segment（段） | ingest 产出的最小正文单元：段落/标题/题注/公式/文献条目。`seg_id` 全篇唯一（P001/H003/FIGCAP002/…），PDF 来源段带 `page`+`bbox`（左上原点，pt），拼接段带多组 span |
| section（章） | 论文自身章节骨架的节点，`sec_id` 形如 `S0`(前置)/`S1`,`S2.1` 语义(实际为顺序编号)/`SREF`(参考文献)/`SAPP1`(附录)。每个 section 带 heading 证据锚点（标题所在 seg/page/bbox/quote） |
| claim（论断） | 一条笔记的基本单元：`text`（笔记文字，任务语言）+ `anchor`（回链）+ `field`（六字段之一）+ `status` |
| anchor（锚点） | `{"seg_id","sec_id","page","bbox","quote","match_form"}`；`quote` 为原文逐字短引（连字/换行连字符归一后必须能在该段找到） |
| knowledge entry（知识点） | `term` + 定义 claim + `variants`（同义/展开形式），去重按 term 归一化 |

## 六字段卡片

| 字段 | 收什么 | 典型锚点位置 |
|---|---|---|
| research_question | 研究问题/假设/动机 | Abstract、Introduction |
| data | 数据集/样本/语料/实验对象与规模 | Data、Methods、Experiments |
| methods | 方法条件：模型/流程/参数/设置（**让结论成立的前提条件**优先记） | Methods、Experimental Setup |
| results | 主要发现：数值、对比、显著性 | Results、Tables/Figures 题注 |
| conclusions | 作者结论与解释 | Conclusion、Discussion |
| limitations | 局限、适用边界、未来工作（**指向具体失效场景**，不写套话） | Limitations、Discussion、Conclusion |

覆盖判据：每字段 ≥1 条 `status=verified` 的 claim。

## claim 提交格式（claims.json，JSON 数组）

```json
[
  {"field": "results", "text": "笔记文字（含数值）", "seg_id": "P042", "quote": "verbatim quote from P042"},
  {"type": "section_purpose", "sec_id": "S3", "text": "...", "seg_id": "P020", "quote": "..."},
  {"type": "knowledge", "term": "BERT", "text": "...", "seg_id": "P004", "quote": "...", "variants": ["..."]},
  {"type": "paper_title", "text": "...", "seg_id": "TITLE001", "quote": "..."}
]
```

可选键：`acknowledge_unverified`（数值在锚点段找不到但确要保留时，以 unverified 入库）、`note`（依据说明）。

## 校验规则（notes_io claims 时逐条执行；verify_notes 独立重放）

| 规则 | 判据 | 失败处置 |
|---|---|---|
| A1 锚点存在 | seg_id 在 segments.json 中 | 拒绝；若 quote 全文检索可唯一定位则自动纠正锚点并记录 |
| A2 引文逐字 | quote 在该段 exact/ligature/dehyphenated 三态匹配 | 拒绝（quote_not_found_in_seg） |
| A3 数值支撑 | claim 文本中每个数字/百分比/科学计数法在该段出现 | 拒绝（除非 acknowledge_unverified） |
| A4 章节一致 | claim 声明的章节 = 锚点段实际章节 | 自动纠正并记录 |
| A5 去重 | 同字段归一化文本相同/包含/Jaccard>0.8 | 拒绝（duplicate_of） |
| A6 知识点 | term 出现在锚点段；term 不与已有条目重复 | 拒绝 |
| A7 覆盖 | 六字段各有 ≥1 verified claim | commit 时 status 降为 partial 并列缺口 |

## result.json 顶层结构

`case_id`、`status`(success/partial/cannot_determine/refused)、`status_reason`、`paper`、`sections[]`（含 purpose 与 heading 锚点）、`card`（六字段→claim id 列表）、`claims{}`、`knowledge_entries[]`、`figures[]`、`coverage`、`verification_summary`（含 rejected 记录）、`anomalies_and_issues`、`uncertainty`、`manual_review_checklist`、`limitations`、`change_records`、`source_info`（含输入 sha256，重复运行可比对）+ `output_contract` 全部必填字段（自动映射见 SKILL.md §3）。

## 章节检测三通道与可复核性

字体法（extractor 字号分类）/ 模式法（编号 1、1.1、罗马数字、命名标题、中文编号、关键词行）/ run-in 法（出版社嵌行标题 "Results We train…"）。三通道结果合并，分歧写入 `outline.disagreements`；编号连贯性检查（最长递增子序列）抑制以数字开头的正文行误切；>40 个字体标题触发洪水抑制（逐行块 PDF）。复核命令：`sections.py audit --work W` 从 segments 独立重算并 diff。
