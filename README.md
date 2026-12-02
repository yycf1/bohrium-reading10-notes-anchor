# 阅读10｜文献总结与结构化笔记：`lit-notes-anchor`

**一句话定位**：把一篇真实论文变成**与章节对应、字段齐备、可继续使用**的结构化笔记的 Skill，核心是脚本硬执行的**锚点回链**——每条笔记必须逐字引用原文片段，脚本核验引文真实出现在所指标的段落、笔记里的数值必须能在该段落找到、章节归属必须与论文自身骨架一致；**没通过核验的论断进不了笔记**。

![Benchmark Comparison](verification/results/benchmark_comparison.png)

## 1. 做了什么（核心突破与架构）

聚焦题面五方向中的**「来源保留 / 锚点回链」**作为突破点，同时把「章节总结（章节对齐）」「论文卡片（字段化）」「知识点提取（可检索）」做到完整可用：

- **三通道章节检测**（`submission/scripts/sections.py`）：字体法（字号分类）+ 模式法（编号 `1`/`1.1`/罗马数字/中英命名标题/关键词行）+ **run-in 法**（Nature 系嵌行标题 "Results We train…"）。两条独立防线处理真实世界的坑：**编号连贯性 LIS**（以数字开头的正文行是中文双栏 PDF 的经典误切，只保留 1,2,3,… 最长递增链）与**标题洪水抑制**（逐行块 PDF 会把整页正文判成标题，>40 个字体标题时只保留模式支持的）。所有分歧记录在 `outline.disagreements`，`sections.py audit` 可从 segments 独立重算骨架并 diff——**章节切分可独立复核**。
- **claim 硬核验管线**（`submission/scripts/notes_io.py`）：模型只写笔记，脚本逐条执行 7 条规则——锚点存在（A1）、引文逐字三态匹配（A2，连字/换行连字符归一）、**数值支撑**（A3：笔记里每个数字/百分比/科学计数法必须出现在锚点段落，编造数值直接拒绝）、章节一致（A4，自动纠正并留痕）、去重（A5）、知识点 term 校验与去重（A6）、六字段覆盖（A7）。被拒的 claim 给出原因，修复增量重跑即可。
- **独立终审**（`submission/scripts/verify_notes.py`）：从 `result.json` 出发**从头重放**全部校验（不信任中间状态）+ 合同完整性 + 状态诚实 + 包限制。锚点核验做了两遍（add 时 + 终审），是"两条独立证据"原则的落实。
- **可检索可复用**：`notes.jsonl` 检索索引（claim/section/knowledge 各一行）+ `notes.md` 人读版（每条带〔seg_id, 页码〕）+ 六字段论文卡片（同领域论文可并排比较）。
- **早期落盘与预算**：ingest 一步就写出含全部合同字段与 `case_id` 的骨架 `result.json`，此后每步原子替换；chunk 按预算优先级排序（摘要/结果/方法在前），超长文诚实声明未覆盖范围。

## 2. 实测结果（带分子与分母）

> 说明：Agent 对照在本地 Windows 11 + GLM-5.3 隔离子代理环境测得（相同提示词、相同权限、仅差是否加载 `skill/`，每论文各 1 次）；正式得分以平台 DeepSeek Harness 在隐藏固定案例上的结果为准。详细数据见 [verification/results/metrics.json](verification/results/metrics.json)。

### 2.1 单元与题面点名异常测试（`verification/test_anomalies.py`）

**17/17 通过**：6 类点名异常（扫描件 A1、加密/权限受限 A2、双栏错序 A3、图表公式图片型 A4、超长文 A5、非中文论文 A6）全部检出→处置→留痕；claim 核验 9 项（含编造数值拒绝、错误锚点自动纠正、重复拒绝、acknowledge 路径、部分完成状态诚实）；BERT 全文重复运行字节一致（R1）；包限制（P1：13 个 UTF-8 文件 ~177KB）。

### 2.2 免费（现成工具）基线 vs Skill 章节骨架

| 论文 | 金标标题在裸 PyMuPDF 文本中可搜到 | Skill 骨架对齐 | 跨页断段拼接（裸→Skill） |
|---|---:|---:|---:|
| BERT（ACL 双栏） | 20/21 | **21/21** | 0→7 |
| 花岗岩综述（中文双栏逐行） | 16/17 | **17/17** | 0→0 |
| MetNet-2（Nature run-in） | 6/7 | **7/7** | 0→8 |

裸文本"能搜到标题"≠章节骨架：无顺序、无章节边界、run-in 标题不是标题、无锚点体系。

### 2.3 三篇真实论文隔离 Agent A/B（金标由人工对照源文独立构建）

| 论文 | 条件 | 金标事实覆盖 | 章节对齐 | 章节顺序 | 锚点独立复核 | 耗时 | 工具调用 |
|---|---|---:|---:|---:|---:|---:|---:|
| BERT | 基线 | 10/11 | 10/21 | 5/21 | n/a（自定义格式） | 585s | 22 |
| BERT | **Skill** | 8/11 | **21/21** | **21/21** | **21/21** | 471s | 17 |
| 花岗岩综述 | 基线 | 8/8 | 11/17 | 9/17 | n/a | 574s | 21 |
| 花岗岩综述 | **Skill** | 7/8 | **17/17** | **17/17** | **27/27** | 568s | 19 |
| MetNet-2 | 基线 | 9/9 | 5/7 | 5/7 | n/a | 530s | 27 |
| MetNet-2 | **Skill** | 8/9 | **7/7** | **7/7** | **19/19** | 700s | 26 |
| **均值** | 基线 | 97.0% | 61.3% | 49.4% | — | | |
| **均值** | **Skill** | 83.0% | **100%** | **100%** | **67/67** | | |

诚实结论：
- **增益成立的主战场是"对得上/找得回"**：章节骨架与顺序 100% vs 61%/49%；全部 67 条 claim 的锚点可被独立脚本逐字复核（基线也自写了引文校验，但其格式各异、无法统一复核，故 n/a）。
- **事实覆盖基线略高（97% vs 83%）**：两个强基线把能搜到的事实都写了；Skill 版漏的 3-4 条集中在"方法条件的数值细节"（语料词数、优化器、区域尺寸）与中文数字形态（"十一"≠"11"）——已在 SKILL.md 增补"六字段最低内容清单 + 数字形态规则"（见 §4 限制与修复），此项在后续运行中可收回。
- 效率持平（471-700s vs 530-585s；工具调用 17-26 vs 22-27），Skill 没有变慢。

## 3. 使用（最小示例）

```sh
S=/path/to/submission            # 安装后为 /skills/weekly-skill
python "$S/scripts/ingest_notes.py" --case case.json --task task.md --out work --result-out result.json
python "$S/scripts/notes_io.py" plan --work work && python "$S/scripts/notes_io.py" chunk --work work 1
#   …写 work/claims.json（格式见 references/notes-schema.md）…
python "$S/scripts/notes_io.py" claims --work work --file work/claims.json
python "$S/scripts/notes_io.py" commit --work work --case case.json --out result.json --md notes.md
python "$S/scripts/verify_notes.py" result.json --work work --case case.json --skill-dir "$S"
python "$S/scripts/notes_io.py" search --work work '关键词'
```

`examples/` 有完整最小示例（输入/claims/输出，输出已标注 `example_only: true`）。依赖：Python 3.10+，优先 pymupdf（缺失自动降 pypdf→pdftotext），OCR 可选；标准流程 8-15 次模型调用。详见 [USAGE.md](submission/USAGE.md)。

## 4. 限制与没做好的地方

1. **事实覆盖的数字形态问题**（A/B 实测发现）：中文数字改写会让数值核验拒绝/金标漏配——已在 SKILL.md 写明"数字一律用原文形态"，属提示层修复，未再重跑 A/B 验证收回。
2. **方法细节清单靠提示而非脚本**：`data/methods` 字段的最低内容（数据规模、优化器、超参）无法由脚本替模型找，只能靠 SKILL.md 的自查清单约束。
3. **图片型图表不猜数值**：图片内容一律 `image_only_or_scan_page`，相关笔记只能锚定题注——这是诚实性的代价，看图才能得到的数值以 unverified 标注。
4. **超乱文档的章节切分会退化**：`network.pdf`（逐行块+编号断序）经 LIS 抑制后仍有 1 个误切章节，已如实记录在 disagreements。
5. **本地 A/B 每条件 1 次**（非协议建议的 ≥2 次），单次随机性未消除；正式对照以平台为准。
6. **轨迹为本地真实流水线运行**的对话记录（含一次真实的 bug 发现-修复-复验循环），非平台运行轨迹。

## 5. 复现

```sh
python verification/test_anomalies.py                 # 17/17
python verification/score_notes.py --gold <gold.json> --result <result.json> --mode skill|json|freeform [--segments work/segments.json]
```

材料：BERT (arXiv/ACL N19-1423)、Attention (1706.03762)、MetNet-2 (Nat Commun s41467-022-32483-x，CC-BY)、中文花岗岩综述——金标事实均从源文直接核对（曾纠正两处凭记忆写错的事实：语料规模与优化器）。
