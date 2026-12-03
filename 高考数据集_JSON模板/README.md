# 高考题目数据集 JSON 收集规范 v1.0.0

每道可独立作答、独立评分的题目是一条记录。核心字段固定，元信息放在 metadata。推荐使用 JSONL：一行一个 JSON 对象，UTF-8 编码；便于增量收集、校验、断点续跑及定位失败记录。示例均为人工构造，不是真实高考题。

## 核心字段

| 字段 | 类型 | 含义与约束 |
| --- | --- | --- |
| schema_version | string | 当前为 1.0.0，用于后续结构升级 |
| id | string | 数据集内唯一且稳定的题目编号；建议使用 UUID 或稳定的来源编号，不用题干哈希作为唯一标识 |
| question_type | string | single_choice 单选、multiple_choice 多选、fill_blank 填空、short_answer 简答 |
| question | string | 完整题干，包含理解本题必需的材料；可用 Markdown 与 LaTeX |
| choices | object | 选项编号到选项内容的映射，如 {"A":"选项一","B":"选项二"}；非选择题固定为 {} |
| answers | array[string] | 选择题为全部正确选项编号；非选择题为多个可接受的完整答案表达 |
| img_url | string 或 null | 主图相对路径，无图为 null；多图见 metadata.assets |
| metadata | object | 来源、试卷、题目位置、标注等元信息 |

模板是待填写表单，空字符串、空对象、空答案不能直接作为有效题目入库。

## 答案语义

- 单选：answers 恰有一个元素，如 ["B"]。
- 多选：answers 为同一组正确选项，如 ["A", "C"]，两项都正确。元素不重复、顺序不影响含义；建议按选项顺序存储。
- 填空或简答：answers 中每个元素都是一个可接受的完整答案，元素之间是“或”的关系。例如 ["x = ±1", "x = 1 或 x = -1"]。
- 多空题：顶层 answers 仍存整题完整答案，按题干空位顺序组合；另用 metadata.answer.answer_slots 记录每个空的候选答案。不能用顶层 ["2", "3"] 表示两个空，否则会误解成两个候选整题答案。
- 多步骤简答：answers 存完整答案，scoring_rubric 存评分要点。文字不完全匹配不代表错误，候选答案无法穷尽所有正确表达。
- 独立评分的小问建议拆分记录，用 parent_id 关联父题。父题材料应复制到小问 question，或在使用数据时显式加载父题；不得因拆分丢失材料。

## 元信息字典

### metadata.source：可追溯来源

- name：来源机构、网站、书籍或题库名称。
- type：建议 official、website、book、pdf、manual、synthetic；synthetic 仅用于明确标注的合成题。
- url：原始来源网页或资源 URL。
- file_path：数据集内原始 PDF、扫描件等文件的相对路径。
- page_numbers：来源文件中的页码数组，使用从 1 开始的文件页序号。
- original_question_id：来源系统里的原题 ID，不同于原卷题号。
- collected_at：采集时间，使用带时区的 ISO 8601 字符串。
- license、attribution：授权信息与署名要求；未知填 null，不推断为可自由使用。

同一题有多个来源时，主要来源放 source，其他来源可放 extensions.additional_sources，元素结构与 source 一致。

### metadata.exam：试卷信息

- name：完整试卷名。
- year：考试年份，整数；不要以采集年份代替。
- date：考试日期 YYYY-MM-DD，未知填 null。
- exam_type：例如 gaokao、mock、practice。
- paper_code、paper_version：原卷代码、卷型（如全国甲卷、新课标 I 卷）。
- province、city、region：适用省、市、地区或全国范围。跨省共用卷可在 extensions.applicable_regions 存数组。
- education_stage、grade：学段、年级。高考题可以标为高中、高三，但应依据来源确认。
- subject：学科名，如数学、物理、语文。
- curriculum_standard、textbook_version：课程标准与教材版本。
- language：内容主要语言，如 zh-CN。
- session：考试场次或上下午信息。
- duration_minutes、total_score：整张试卷时长、总分，数值型。

### metadata.position：原卷位置与关联

- section：题型大题或章节名，如“二、多项选择题”。
- question_number：原卷题号，字符串，如 "12"。
- subquestion_number：小问题号，字符串，如 "(2)"。
- parent_id：父题记录 ID，没有父题为 null。
- group_id：共用阅读材料、实验材料或图组的题目组 ID。

### metadata.content：教学标签

- knowledge_points、competencies、tags：字符串数组，分别存知识点、能力、其他标签。
- difficulty：建议 easy、medium、hard，未标注为 null。
- difficulty_basis：难度依据，如专家标注或实际作答统计；不要把主观标签当成统计结论。
- score：本题满分，数值型。
- estimated_time_seconds：预计作答秒数，数值型。

### metadata.answer：答案与评分

- explanation：解题过程或解析。
- answer_source：答案出处，如“官方参考答案”或“人工解答”。
- scoring_rubric：评分说明文本；复杂分步规则可放 extensions。
- answer_slots：多空题的分空信息，按题干顺序排列；每项包含 slot_id、answers（该空候选答案列表）、score（该空分值或 null）。其余题型通常为 []。

### metadata.assets：图片与其他资源

数组，每项建议使用以下结构：

```json
{
  "asset_id": "fig_1",
  "path": "images/demo_001_fig1.png",
  "type": "image",
  "role": "question",
  "choice_id": null,
  "caption": "图 1",
  "alt_text": "图像内容的文字描述"
}
```

- 所有本地资源路径都相对于数据集根目录，统一使用 /；禁止绝对路径和 .. 路径段。
- img_url 若非 null，应对应 assets 中的一张主图。
- role 建议 question、choice、explanation；选项图填写 choice_id。
- 题干、选项或解析可用 Markdown 引用相对路径，如 ![图1](images/demo_001_fig1.png)。
- 多图全部列在 assets 中，img_url 只保留主图以兼容简单读取程序。

### metadata.quality：质量状态

- status：pending 待核验、verified 已核验、needs_review 存疑、rejected 不合格。
- transcription_method：manual、ocr、import 等。
- has_ocr：布尔值或 null。
- ocr_confidence：0 到 1 的数值或 null；记录 OCR 引擎提供的含义，不等同于答案可信度。
- reviewed_by、reviewed_at：核验人和带时区的核验时间。
- issues：质量问题字符串数组。

### metadata.provenance 与 extensions

- created_at、updated_at：带时区的记录创建和更新时间。
- annotator：录入人员或系统名称。
- original_text：清洗前原始文字，可用于追查 OCR 或排版错误。
- transformations：处理步骤字符串数组，如“统一全角标点”“修复公式 OCR”。
- extensions：项目特有的扩展字段，不随意改变核心字段的类型。

## 入库与整理约定

1. 未知标量填 null；空列表填 []；非选择题 choices 填 {}。禁止用“未知”“无”“N/A”混代 null。题干、ID、题型和答案必须填写。
2. 入库至少应有可追溯来源，以及已确认的试卷名、年份、学科；确实缺失的信息保留 null，并在 issues 中说明，状态设为 needs_review。
3. 选择题至少有两个选项；answers 中所有编号必须存在于 choices。非选择题 answers 至少有一个非空字符串。
4. 使用标准 JSON，不加注释、不加尾随逗号；公式中的反斜杠需要 JSON 转义，例如 "\\frac{1}{2}"。
5. 每条记录独立校验；失败记录保留原始内容和错误原因，进入隔离文件，不混入有效题集或统计。批次汇总区分尝试数、有效数、失败数、跳过数与是否完全覆盖。
6. 保留稳定 ID 与来源文件，支持断点续录和单独修复失败项。去重时综合题干、选项、图片、来源和题号，保留来源关联。
7. 同一试卷、共用材料题组和重复题应分配到同一数据集划分，减少训练集与测试集间的内容泄漏。

## 文件

- question.template.json：单条空白采集模板。
- questions.examples.json：五条示例，包括单选、多选、填空、简答和多空题。
- questions.examples.jsonl：相同示例的逐行格式。

此处提供的是结构与采集约定，未附可执行的 JSON Schema 校验器。
