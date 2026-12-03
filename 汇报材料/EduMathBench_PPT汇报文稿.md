# EduMathBench 汇报 PPT 文稿

配套结构图与结果图位于 `汇报材料/ppt_figures/`，可直接插入对应页面：

| 页码 | 图表文件 | 用途 |
|---:|---|---|
| 第 3 页 | `ppt_figures/ppt_fig1_architecture.png` | 项目总体架构图 |
| 第 4 页 | `ppt_figures/ppt_fig2_dataset.png` | 题库配额与划分图 |
| 第 8 页 | `ppt_figures/ppt_fig3_eval_flow.png` | 评测程序流程图 |
| 第 10 页 | `ppt_figures/ppt_fig4_main_results.png` | 主评测成绩与图文对比图 |
| 第 13 页 | `ppt_figures/ppt_fig5_thinking_contrast.png` | 300 题轻度思考对照图 |
| 第 14 页 | `ppt_figures/ppt_fig6_case60.png` | 第 60 题案例对比图 |

---

## 第 1 页：封面

- 标题：EduMathBench：中文初中数学评测基准与国产大模型实测
- 副标题：题库构建、评测流程与六家模型测试结果
- 基本规模：1,800 道单选题 / 300 道变式题 / 6 家国产大模型 / 300 题思考对比
- 汇报人：XXX　　日期：2026 年 11 月

---

## 第 2 页：目录

1. 总体架构与题库构成（第 3–4 页）
2. 原题采集与数据库存储（第 5 页）
3. 数据清洗与公式图转文字（第 6 页）
4. 变式题构造、复核与去重（第 7 页）
5. 评测输入、提示词与模型配置（第 8–9 页）
6. 正式评测结果与完整案例（第 10–14 页）
7. 按课程模板导出与核对（第 15 页）

---

## 第 3 页：项目总体架构

![图 1 项目总体架构图](ppt_figures/ppt_fig1_architecture.png)

- 本项目包含两部分工作：一是构建中文初中数学四选一评测题库（EduMathBench），二是编写多模型评测与统计程序，用于测试六家国产大模型在文字解题、看图解题、条件改写及开启轻度思考下的表现。
- 整体流程分为四层：网页原题采集入库 → 文本清洗、公式图转文字与变式复核 → 题目去重与题库冻结 → 模型评测、结果统计与课程模板导出。
- 工程实现遵循三项原则：原始网页和图片全部留存可查；模型推理阶段只输入题目不含答案，计分程序单独读取答案表；清洗、统计与导出均可离线重算。

---

## 第 4 页：题库规模与划分

![图 2 题库配额与划分图](ppt_figures/ppt_fig2_dataset.png)

- 最终题库共 1,800 道四选一单选题，七、八、九年级各 600 题，每个年级由 500 道公开原题和 100 道纯文字变式题组成。
- 题目覆盖数与式、方程与不等式、函数、几何、统计与概率五个模块。按人教版初中数学进度，七年级不设函数，九年级数与式并入方程和函数综合考查，这两项配额为 0。
- 1,500 道公开原题中，基础、中等、困难分别为 600、600、300 题，其中 260 题带图、1,240 题纯文字；300 道变式均为纯文字题，难度为 120、121、59。
- 数据集划分为开发集 `dev`（150 题，每年级 50 题，不含变式，内含 100 题调试子集 `debug`）与正式测试集 `test`（1,650 题，含 1,350 道原题和全部 300 道变式），母题与对应变式统一置于测试集内。

---

## 第 5 页：原题采集与数据库存储

- 1,500 道公开原题中，1,137 道由采集程序从公开题库抓取，主要来自牛题库（1,105 道）和菁优网（32 道）；二一组卷网与出卷网在试采中触发每日答案查看额度上限后停止扩采。其余 363 道来自既有已核验网页题库，其中 304 道出自 21 世纪教育网等 8 个公开站点。
- 静态页面通过 Python 标准库 `urllib` 直接请求；需要登录或动态渲染的页面通过 Playwright 打开本地 Edge 保存渲染后的网页（不导出本地凭据）。解析阶段使用 `lxml` 按每道题的 `q-detail` 卡片提取题干、四选项和答案，避免缺答案时误取相邻题目；删除注释节点前先回接注释后的紧邻正文，防止题干截断。
- 采集结果统一保存在本地 SQLite 数据库 `data/benchmark_web_v0.2/state.sqlite` 中，包含三张表：
  - `pages` 表（主键 `url`）：记录 252 份原始网页的本地路径、SHA-256 哈希和状态，重跑时优先读取本地缓存；
  - `items` 表（联合主键 `site, native_id`）：存储 2,142 条去重后的候选题，避免同一题在不同知识点筛选页下重复入库；
  - `jobs` 表（主键 `url`）：记录 245 个分页任务的执行进度。

```python
# 来源：scripts/rebuild_web_benchmark.py（第 32–38、78–82 行）
def db():
    con = sqlite3.connect(OUT / 'state.sqlite')
    con.execute('CREATE TABLE IF NOT EXISTS pages (url TEXT PRIMARY KEY, site TEXT, raw_path TEXT, sha256 TEXT, state TEXT, acquired_at TEXT, error TEXT)')
    con.execute('CREATE TABLE IF NOT EXISTS items (site TEXT, native_id TEXT, record TEXT, PRIMARY KEY(site, native_id))')
    con.execute('CREATE TABLE IF NOT EXISTS jobs (url TEXT PRIMARY KEY, state TEXT, candidates INTEGER, finished_at TEXT)')
    return con

def cached_fetch(url, platform, collector, con, force=False):
    row = con.execute('SELECT raw_path, state FROM pages WHERE url=?', (url,)).fetchone()
    if row and row[1] == 'saved' and not force:
        path = OUT / row[0]
        if path.exists(): return path.read_bytes(), path
```

- 以上代码负责初始化三张数据表和读取本地网页缓存。只要 `pages` 表中已记录为 `saved`，重新解析时即可离线读取本地 HTML，不再重复请求源站。单题 HTML 解析逻辑见 `scripts/site_crawler/edumath_crawler.py`（第 115–127、218–232 行）。

---

## 第 6 页：数据清洗与公式图转文字

- 网页原题的排版格式不统一，存在混用上标标签、`$$x$$` 误用以及平台自定义宏等问题。`scripts/question_format.py`（第 13–84 行）先识别 `$...$` 等数学公式区间，将其与中文正文分开处理，统一替换为标准符号，并只在公式区间外部处理填空下划线和省略号，避免破坏数学表达式。
- 初步清洗后，题库包含 1,149 张唯一源图（1,283 处引用）。检查发现，其中大多数并非几何图形，而是网页将分式、根式等简单表达式切成的低分辨率小图。如果保留为图片输入，既会在纯代数题上引入识图误差，也容易因尺寸过小被多模态接口拒收。
- 我们对全部 1,149 张图片逐一分类归档，并通过脚本将公式图转为文本：
  - 779 张公式图（911 处引用）全部转为标准 LaTeX 文本，例如牛题库 `1754100` 题选项 D 中的 `[图片:bf4f3746f39e11f3]×20` 替换为 `$\frac{a+b}{2}$ ×20`；
  - 移除 4 张空白占位图（5 处引用）和 1 张多余装饰图；
  - 仅保留解题必需的 362 张几何或统计图（363 处引用）与 3 张原表（3 处引用），带图题由 462 道减少至 260 道。同时，`scripts/review_release_assets.py`（第 84–109 行）拦截全部答案和解析图片，避免混入评测输入。

```python
# 来源：scripts/convert_question_images_to_text.py（replace_markers，第 47–58 行）
def replace_markers(text, replacements):
    math_ranges = [match.span() for match in EXISTING_MATH.finditer(text)]
    def replace(match):
        replacement, math = replacements[match[0]]
        if not math:
            return replacement
        if any(start < match.start() < end for start, end in math_ranges):
            return replacement
        return f' \u0024{replacement}\u0024 '
    return SOURCE_MARKER.sub(replace, text).strip()
```

- 回填公式文本时，如果原图片占位符已经处在 `$...$` 公式内部，直接再加 `$` 会拼出 `$$...$$` 导致格式错误。`replace_markers` 先扫描已有公式区间，落在内部则直接展开，位于外部才补足 `$`。完成后全库 9,000 个文本字段、4 套标准答案和分集文件均通过一致性校验。

---

## 第 7 页：变式题构造、复核与去重

- 仅测公开原题难以区分模型是掌握了解法还是记住了原题。因此从测试集选取 300 道不重复的母题（每年级 100 道），每道编写 1 道纯文字变式题。改编时要求实质调整数值比例、几何条件、边界方向或设问方式，保留原知识点和解题逻辑，不允许只改人名或打乱选项顺序；带图母题仅在纯文字能够完整无歧义描述条件时才改写，否则更换母题。
- 为检查全库 1,800 题的质量，`scripts/build_ai_review_six.py` 将题库平均分为 6 份各 300 题的复核包，母题与对应变式固定分在同一包内，并在 6 包间均衡年级、难度、模块和含图题数量（每包约 103–104 题）。回收反馈后通过 `scripts/merge_review_feedback.py` 校验题目哈希并汇总，共完成 397 处字段修订（含 22 题答案更正），剔除 3 道异常题（条件缺失、统计表缺失、混入生物题），对争议题目逐一复算定稿。
- 不同网站对同一道原题常调整空格、标点或打乱选项顺序。去重时先把题面里的图片占位符替换为图片内容的 `sha256` 哈希，再对规范化后的四个选项排序生成整题指纹。指纹相同时进一步比对两边正确答案指向的选项文字：内容一致（仅选项重排）则合并来源保留主记录，内容冲突则直接排除。

```python
# 来源：scripts/rebuild_web_benchmark.py（第 381–389 行）
def canonical_content(q, value):
    images = {a.get('placeholder', '[图片:' + a.get('asset_id', '') + ']'): a['sha256']
              for a in q.get('image_assets', []) if a.get('sha256') and a.get('role') not in ('answer', 'solution')}
    for token, digest in images.items():
        value = value.replace(token, '[sha256:' + digest + ']')
    return site.canonical(value)

def identity(q):
    return hashlib.sha256((canonical_content(q, q['question'])
        + json.dumps(sorted(canonical_content(q, x) for x in q['options'].values()), ensure_ascii=False)).encode()).hexdigest()
```

- 这两段函数先将图片占位符转为内容哈希，再对四个选项排序并与题干拼接求 SHA-256 指纹，使跨站点更换图片链接或重排选项的重复题仍可被准确识别。

---

## 第 8 页：评测输入构造与提示词

![图 3 评测程序流程图](ppt_figures/ppt_fig3_eval_flow.png)

- 评测程序 `scripts/eval_engine.py` 在执行层严格分离输入与答案：模型推理只读取 `inputs/*_inputs.jsonl` 并校验文件哈希，若记录中存在 `answer`、`gold`、`solution` 或 `explanation` 字段则直接报错中止；评分由独立的 `score_run()` 读取 `answers/*` 离线完成。
- 对于带图题，请求构造器先拼接题干与四选项文本，再按字段出现顺序附加图片位置说明及 Base64 图像块。针对部分多模态接口拒绝极窄小图的问题，编码前仅在短边不足的图片四周居中补纯白像素而不做缩放（常规阈值 32 像素；GLM 正式运行中对 30 道题的 51 张极窄图离线补白至 64 像素，裁剪核验原图区域未改变）。接口密钥由 `.env.local` 载入，禁用 HTTP 重定向并在写日志前自动脱敏。
- 所有模型统一使用 `emb-choice-v2` 提示词与 16,384 token 输出上限，减少长推导被截断以及末尾照抄示例“A-D”的情况：
  > 请先简要说明解题依据。最后一行以“最终答案：”开头，冒号后只写你实际选中的一个大写字母（从 A、B、C、D 中选一个）。答案标签只出现一次，正文不要使用任何答案标签。最后一行不要附选项内容、解释、标点或第二个字母。

```python
# 来源：scripts/eval_engine.py（build_request，第 554–568 行）
def build_request(item: dict, backend: dict, image_blocks: list[dict], *, system_prompt: str = SYSTEM_PROMPT) -> dict:
    text = item["question"] + "\n\n" + "\n".join(f"{key}. {item['options'][key]}" for key in LABELS)
    content = [{"type": "text", "text": text}, *image_blocks] if image_blocks else text
    request = {"model": backend["model"],
               "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": content}]}
    if backend.get("temperature", 0) is not None:
        request["temperature"] = backend.get("temperature", 0)
    request[backend.get("output_token_parameter", "max_tokens")] = backend["max_output_tokens"]
    extra = backend.get("request_extra", {})
    if not isinstance(extra, dict) or REQUEST_EXTRA_RESERVED.intersection(str(key).lower() for key in extra):
        raise EvaluationError("request_extra contains protected request fields")
    request.update(copy.deepcopy(extra))
    return request
```

- `build_request` 将系统提示词、题干四选项、按顺序排列的图片块以及各模型的温度和思考参数组装为标准请求，同时禁止额外参数覆盖受保护字段。

---

## 第 9 页：模型配置与实验设计

- 正式评测在 1,650 题测试集上调用了六家国产大模型（配置位于 `config/formal_v04_16384/`），统一采用 `emb-choice-v2` 提示词和 16,384 输出上限：

| 模型（配置标识） | 思考模式 | 温度设置 | 运行范围 |
|---|---|---|---|
| `doubao-seed-2-1-lite-260915` | 主测关闭，对照开 `low` | `0` | 1,650 题主测 + 300 题对照 |
| `qwen3.8-flash` | 主测关闭，对照开 `low` | `0.6`（平台推荐） | 1,650 题主测 + 300 题对照 |
| `deepseek-flash` | 主测关闭，对照开 `low` | `0`（开思考时省略） | 1,650 题主测 + 300 题对照 |
| `glm-5.3-flash` | 强制开启 `low` | `0` | 1,650 题主测（补白恢复 30 题） |
| `MiniMax-M3.1-Flash` | 自适应 `low` | 固定为 `1`（省略字段） | 1,650 题主测 |
| `kimi-k3` | 请求 `low` | 固定为 `1`（省略字段） | 因成本较高，485 题后中止留档 |

- 为评估轻度思考模式的实际效果，针对支持思考开关的前三家模型，使用 `scripts/formal_eval_v04.py`（第 62–100 行）按固定种子 `20261119` 从测试集抽取 300 题（`test300.json`），包含 90 对母题与变式、60 道带图题和 77 道困难题，覆盖 210 个独立题族。关闭组复用主评测答卷，开启组统一传 `reasoning_effort=low` 重测。整轮正式实验共发送 9,854 次请求（含前期预检共 10,072 次，在 11,500 次总限额内）。
- 统计 300 题配对差值的置信区间时，考虑到母题与变式存在内部相关性，不将 300 题视为完全独立样本，而是按 `family_id` 聚类进行 5,000 次重抽样。

```python
# 来源：scripts/formal_report_v04.py（第 93–114 行节选）
bucket = groups[item.get('family_id') or k]
bucket[0] += int(new) - int(old); bucket[1] += 1

def confidence_interval(groups, iterations=5000):
    clusters = [groups[k] for k in sorted(groups)]
    rng = random.Random(SEED); estimates = []
    for _ in range(iterations):
        numerator = denominator = 0
        for delta, n in rng.choices(clusters, k=len(clusters)):
            numerator += delta; denominator += n
        estimates.append(numerator / denominator)
    return [percentile(estimates, 0.025), percentile(estimates, 0.975)]
```

- 上述代码将同一题族内的得分变化合并为一个聚类单元，再执行 5,000 次 Bootstrap 重抽样，取 2.5% 与 97.5% 分位数得到 95% 置信区间，避免高估统计显著性。

---

## 第 10 页：主评测结果与传输异常分析

![图 4 主评测成绩与图文对比图](ppt_figures/ppt_fig4_main_results.png)

- 主评测（1,650 题）采用两项口径：主正确率以全部已尝试题数为分母（超时、传输错误和解析失败均计错）；有效答卷准确率以成功解析出唯一 A–D 字母的答卷数为分母。

| 模型 | 思考设置 | 正确 / 已尝试 | 主正确率 | 有效答卷 | 有效答卷准确率 | 中位 / P95 耗时 | 总 Token（万） | 估算费用 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 豆包 Seed 2.1 Lite | 关闭 | 1,618 / 1,650 | **98.06%** | 1,649 | 98.12% | 3.27s / 8.49s | 117.90 | 1.75 元 |
| Qwen3.8-Flash | 关闭 | 1,572 / 1,650 | **95.27%** | 1,594 | **98.62%** | 5.45s / 25.46s | 117.01 | 2.60 元 |
| DeepSeek Flash | 关闭 | 1,564 / 1,650 | **94.79%** | 1,647 | 94.96% | **1.42s / 2.50s** | 51.67 | 2.24 元 |
| GLM-5.3-Flash | 强制 low | 1,560 / 1,650 | **94.55%** | 1,648 | 94.66% | 2.95s / 14.13s | **50.76** | **0.87 元** |
| MiniMax M3.1 Flash | 自适应 low | 1,532 / 1,650 | **92.85%** | 1,610 | 95.16% | 3.49s / 23.98s | 112.56 | 2.82 元 |
| Kimi K3（485 题中止） | 请求 low | 474 / 485 | 97.73% | 484 | 97.93% | 8.04s / 27.02s | 28.22 | 18.45 元 |

- 豆包 Seed 2.1 Lite 综合表现排第一，主正确率 98.06%，1,650 题中 1,649 题成功解析，仅 1 题超时。
- 仅看主正确率容易产生误判：Qwen3.8-Flash（95.27%）和 MiniMax（92.85%）排名靠后，且两者在“统计与概率”模块的表面正确率分别只有 77.10% 和 78.97%。核查逐题状态日志发现，千问的 45 次 `transport_error` 和 MiniMax 的 39 次 `transport_error` 全部集中在顺序执行末尾的“统计与概率”模块。
- 排除传输故障后，千问的有效答卷准确率达到全场最高的 98.62%，千问与 MiniMax 在“统计与概率”有效作答上的正确率分别为 97.63%（165/169）和 96.57%（169/175），说明分数落差主要来自接口连接不稳定，而非数学能力不足。
- 速度与成本方面，DeepSeek 关闭思考时响应最快（P95 2.50 秒）；GLM 跑完 1,650 题估算费用最低（0.87 元，有效覆盖率 99.88%）；Kimi 因单价较高在 485 题（18.45 元）中止，不参与完整排名。

---

## 第 11 页：分年级、模块与难度成绩

| 维度 | 分组（题数） | 豆包 2.1 Lite | Qwen3.8-Flash | DeepSeek Flash | GLM-5.3-Flash | MiniMax M3.1 |
|---|---|---:|---:|---:|---:|---:|
| 年级 | 七年级（550） | 98.00% | **98.55%** | 95.82% | 96.00% | 95.64% |
| | 八年级（550） | **97.64%** | 96.91% | 93.45% | 93.64% | 94.55% |
| | 九年级（550） | **98.55%** | 90.36%* | 95.09% | 94.00% | 88.36%* |
| 模块 | 数与式（333） | 98.50% | **98.80%** | 96.70% | 97.90% | 94.59% |
| | 方程与不等式（380） | 98.68% | **99.47%** | 96.58% | 95.79% | 97.11% |
| | 函数（329） | **99.09%** | 98.78% | 96.05% | 94.83% | 94.83% |
| | 几何（394） | **95.18%** | **95.18%** | 89.59% | 89.85% | 93.15% |
| | 统计与概率（214） | **100.00%** | 77.10%* | 96.26% | 95.33% | 78.97%* |
| 难度 | 基础（654） | **98.62%** | 95.72% | 95.87% | 96.33% | 94.04% |
| | 中等（656） | **98.02%** | **98.02%** | 95.27% | 94.51% | 93.45% |
| | 困难（340） | **97.06%** | 89.12% | 91.76% | 91.18% | 89.41% |

*\* 注：标星处受千问（45 次）与 MiniMax（39 次）尾部传输错误影响。*

- 在数与式、方程与不等式、函数三个偏代数计算的模块中，五家模型大多处于 95% 至 99.5% 之间（千问方程 99.47%，豆包函数 99.09%、统计 100.00%）。
- 排除传输错误后，几何（394 题）是五家共同表现最低的模块，DeepSeek（89.59%）和 GLM（89.85%）均低于 90%。
- 基础题和中等题上各模型差距不大，但在 340 道困难题中梯度拉大：豆包保持在 97.06%，其余四家在 89% 至 92% 之间。

---

## 第 12 页：带图题表现与母题变式对比

| 维度 | 分组（题数） | 豆包 2.1 Lite | Qwen3.8-Flash | DeepSeek Flash | GLM-5.3-Flash | MiniMax M3.1 |
|---|---|---:|---:|---:|---:|---:|
| 图文 | 无图题（1,402） | **98.86%** | 96.29% | 96.93% | 96.50% | 94.01% |
| | 带图题（248） | **93.55%** | 89.52% | 82.66% | 83.47% | 86.29% |
| | 其中：几何带图（146） | **91.78%** | 88.36% | 80.82% | 81.51% | 85.62% |
| 题型 | 全部原题（1,350） | **97.70%** | 94.96% | 94.00% | 94.00% | 92.74% |
| | 纯文字原题（1,102） | **98.64%** | 96.19% | 96.55% | 96.37% | 94.19% |
| | 变式题·全纯文（300） | **99.67%** | 96.67% | 98.33% | 97.00% | 93.33% |
| 母变配对 | 联合正确率（300 对） | **97.67%** | 95.00% | 94.33% | 94.33% | 90.00% |
| （300 对） | 母对时变式仍对 | **99.66%** | 96.94% | 98.61% | 97.59% | 93.75% |
| | 母对变错 / 母错变对 | 1 / 6 | 9 / 5 | 4 / 12 | 7 / 8 | 18 / 10 |

- 带图题是当前轻量多模态模型的主要短板。无图纯文字题上五家均在 94.01% 至 98.86%，加入图片后整体下降 5.3 至 14.3 个百分点；在 146 道带图几何题中，DeepSeek（80.82%）与 GLM（81.51%）比各自无图几何题低约 13 至 14 个百分点。
- 表面上五家模型的变式得分高于全部原题，这是因为 300 道变式均为纯文字，而 248 道带图题全部包含在原题中。若剔除图题，将 300 道变式与 1,102 道纯文字原题直接对比，两者正确率处于同一水平，未出现明显的“记住原题但不会做变式”现象。
- 配对观察 300 组母题与变式的迁移稳定性，豆包联合正确率最高（97.67%，母对变错仅 1 例），DeepSeek 在母题答对条件下的保持率为 98.61%（母对变错 4 例），MiniMax 则出现 18 例母题答对但变式答错的情况（保持率 93.75%）。

---

## 第 13 页：轻度思考模式对照实验（300 题）

![图 5 300 题轻度思考对照图](ppt_figures/ppt_fig5_thinking_contrast.png)

在固定 300 题（90 对母变式、60 题带图、77 题困难）上对比关闭思考与开启 `low` 档思考：

| 模型 | 关闭 → 开启 | 总体差值（95% 聚类 CI） | 错变对 / 对变错 | 困难(77)增益 | 带图(60)增益 | 90 对联合变化 | 总 Token（万） | P95 耗时 | 费用（元） |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek Flash | 95.00% → 99.33% | **+4.33 pp** `[+1.92, +7.07]` | 14 / 1 | **+10.39 pp** | **+15.00 pp** | 95.56% → **100%** | 11.09 → 22.93 | 2.70s → 11.92s | 0.51 → 1.41 |
| 豆包 2.1 Lite | 98.00% → 99.00% | +1.00 pp `[-0.67, +2.90]` | 5 / 2 | +2.60 pp | +5.00 pp | 96.67% → 98.89% | 25.84 → 39.80 | 10.63s → 31.49s | 0.37 → 0.75 |
| Qwen3.8-Flash | 97.33% → 97.33% | 0.00 pp `[-2.29, +2.33]` | 6 / 6 | +3.90 pp | +5.00 pp | 97.78% → 95.56% | 23.68 → 25.20 | 24.94s → 25.69s | 0.53 → 0.56 |

- DeepSeek Flash 的提升最显著，总体提高 4.33 个百分点，95% 聚类置信区间严格大于 0，14 题改对且仅 1 题改错。增益主要来自困难题（68/77 升至 76/77，+10.39 pp）和带图题（50/60 升至 59/60，+15.00 pp），这两组没有出现改错，90 对母变式全部答对。代价是总 Token 约翻倍，P95 延迟从 2.70 秒升至 11.92 秒，费用由 0.51 元增至 1.41 元。
- 豆包关闭模式下基线已达 98.00%，开启 `low` 档后升至 99.00%，置信区间跨零、提升不显著，而 P95 时延从 10.63 秒拉长至 31.49 秒，费用翻倍。
- Qwen3.8-Flash 在困难题和带图题上多做对 3 至 4 题，但同时在部分原本答对的常规纯文字题上改错（6 进 6 出，净变化 0.00 pp），两种模式下的 Token 和耗时相近。

---

## 第 14 页：完整案例：第 60 题全流程演示

![图 6 第 60 题案例对比图](ppt_figures/ppt_fig6_case60.png)

以七年级几何困难题第 60 题（`EMB-P-WEB2-TIKU-1754094`）为例，说明一道题从入库到评测与导出的完整过程：

1. 采集入库：程序从牛题库抓取 1754094 号题并存入 `state.sqlite`。题目在斜置网格中给出平行四边形 $ABCD$（$E$ 在 $AD$ 上），要求从四张网格选项图中选出满足 $S_{\triangle FBC} > S_{\triangle EBC}$ 的点 $F$，标准答案为 D。
2. 清洗留图：图片分类确认 5 张网格图均为解题必需图形，保留 1 张题干图 `[图1]` 和 4 张纯图选项（记录为 `见选项A配图[图2]` 至 `见选项D配图[图5]`），划入 `test` 测试集。
3. 模型作答对比：评测引擎按顺序发送题干、选项提示和 5 张 Base64 图像，配合 `emb-choice-v2` 提示词测试六家模型。查看原始输出日志可见：
   - 豆包、千问和 DeepSeek 在作答开头均正确写出了几何依据（同底 $BC$，面积更大等价于点 $F$ 到 $BC$ 的距离大于 $E$，因此 $F$ 必须落在直线 $AD$ 远离 $BC$ 的外侧）。但在对照四张配图时，三家都将位于 $D$ 右上方、实际仍处于 $AD$ 与 $BC$ 之间的选项 A 误判为外侧；GLM 误选了多边形内部的 B。
   - MiniMax 没有仅凭视觉判断斜线位置，而是读取网格坐标（左上角为原点，设 $A(1,4)$、$B(2,7)$、$C(5,4)$、$D(4,1)$、$E(3,2)$），写出直线 $BC: x+y=9$ 和条件 $|x+y-9|>4$，逐图代算得出正确答案 D（Kimi 也选对了 D）。
4. 模板导出：导出课程 JSON 提交包时，`[图1]` 至 `[图5]` 转为 Markdown 相对图链 `![图n](images/<sha256>.png)` 并通过逆向比对校验。

该案例表明，多模态模型在几何图题上出错往往并非缺乏定理知识，而是斜向二维空间相对位置判断失准；将视觉坐标显式代数化有助于规避这类识图误差。

---

## 第 15 页：按课程模板导出与核对

- 为满足统一的数据集提交格式，通过 `scripts/export_json_submission.py` 将 1,800 题和 365 张唯一原图（对应 366 次引用）按 `高考数据集_JSON模板/question.template.json`（v1.0.0）导出至 `deliverables/EduMathBench_JSON提交版/`，目录包含 `questions.jsonl`、`images/`、划分名单 `splits/*.txt` 及汇总清单 `manifest.json`。
- 转换过程主要完成三项处理：
  - 将题干与选项中的 `[图n]` 占位符统一转换为 Markdown 相对路径 `![图n](images/<sha256>.ext)`；主图 `img_url` 优先取首张题干图，无题干图时取首张选项图。
  - 原题在 `metadata.source.type` 标注为 `website`，变式标注为 `synthetic`，并在 `extensions.parent_source` 保留母题完整溯源信息。
  - 无法核实原卷名称或考试年份的记录统一填 `null`，并在 `metadata.quality.issues` 中明示。
- 导出后执行 `validate_export()` 校验：将每条记录中的 Markdown 图链逆向还原回原 `[图n]` 占位符，与冻结输入 `inputs/all_inputs.jsonl` 逐题逐字段比对，并核查全部 365 张图片的 SHA-256 及 1,800 个题族的跨集隔离性，全部 1,800 条记录零误差通过。

```python
# 来源：scripts/export_json_submission.py（validate_export，第 245–255 行）
fields = {'question': r['question'], **{f'options.{k}': v for k, v in r['choices'].items()}}
original = items[i]
require(len(m['assets']) == len(original['image_assets']), f'{i}: asset count differs')
for a, source in zip(m['assets'], original['image_assets'], strict=True):
    field = 'question' if a['role'] == 'question' else f"options.{a['choice_id']}"
    require(field == source['field'] and image_hashes.get(a['path']) == source['sha256'], f'{i}: asset binding differs')
    link = f"![{a['caption']}]({a['path']})"
    require(fields[field].count(link) == 1, f'{i}: linked image was lost or repeated')
    fields[field] = fields[field].replace(link, source['placeholder'], 1)
require(fields == {'question': original['question'], **{f'options.{k}': v for k, v in original['options'].items()}},
        f'{i}: text differs from frozen inputs after reversing image links')
```

- 该校验将导出记录中的 Markdown 图链逆向替换回原占位符，再与冻结输入逐字段比对，确认转换过程中没有出现文本丢失、图片错位或哈希不一致。

