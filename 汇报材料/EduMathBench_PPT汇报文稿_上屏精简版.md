# EduMathBench 汇报 PPT 文稿（上屏精简版，共 17 页）

本稿由完整底稿 [EduMathBench_PPT汇报文稿.md](EduMathBench_PPT汇报文稿.md) 拆分为“上屏内容 + 演讲者备注”两层结构：每页上屏文字控制在 60–115 字左右、表格不超过 6 列、图与代码块分开排布，完整数据与过程说明保留在对应页的演讲者备注中。

配套配图位于 `汇报材料/ppt_figures/`（已按经典论文与 Visio 风格重绘）：

| 页码 | 图表文件 | 用途 |
|---:|---|---|
| 第 3 页 | `ppt_figures/ppt_fig1_architecture.png` | 项目总体架构图 |
| 第 4 页 | `ppt_figures/ppt_fig2_dataset.png` | 题库规模与划分图 |
| 第 8 页 | `ppt_figures/ppt_fig3_eval_flow.png` | 评测程序流程图 |
| 第 11 页 | `ppt_figures/ppt_fig4_main_results.png` | 主评测成绩与图文对比图 |
| 第 15 页 | `ppt_figures/ppt_fig5_thinking_contrast.png` | 300 题轻度思考对照图 |
| 第 16 页 | `ppt_figures/ppt_fig6_case60.png` | 第 60 题案例对比图 |

---

## 第 1 页：封面

### 上屏内容
- 主标题：EduMathBench：中文初中数学评测基准与国产大模型实测
- 副标题：题库构建、评测流程与六家模型测试结果
- 核心规模：1,800 道单选题 · 300 道变式题 · 6 家国产模型 · 300 题思考对照
- 汇报人：XXX　　日期：2026 年 11 月

### 演讲者备注
各位老师、同学好。今天汇报的项目是 EduMathBench，围绕中文初中数学四选一评测题库的构建、多模型盲测评测程序实现，以及六家国产轻量大模型在 1,650 题正式测试集和 300 题思考对照集上的实测结果展开。

---

## 第 2 页：目录

### 上屏内容
1. 总体架构与题库构成（第 3–4 页）
2. 原题采集与数据库存储（第 5 页）
3. 数据清洗与公式图转文字（第 6 页）
4. 变式题构造、复核与去重（第 7 页）
5. 评测流程、提示词与实验设计（第 8–10 页）
6. 正式评测结果与第 60 题案例（第 11–16 页）
7. 按课程模板导出与核对（第 17 页）

### 演讲者备注
汇报按工程执行顺序分为七个部分，前四部分讲题库如何采集、清洗、改写和冻结，第五部分讲评测引擎与实验配置，第六部分展示主评测、分维度、思考对照结果和第 60 题完整案例，最后说明课程 JSON 模板导出与校验。

---

## 第 3 页：项目总体架构

### 上屏内容
![图 1 项目总体架构图](ppt_figures/ppt_fig1_architecture.png)

- 项目包含中文初中数学题库构建（1,800 题）与多模型盲测评测两部分。
- 流水线涵盖采集入库、清洗变式去重、盲测推理以及离线计分导出。
- 原始网页与图像全程留底，推理输入与标准答案物理分离，统计与导出支持离线复算。

### 演讲者备注
项目由两块核心工作组成：一是构建中文初中数学四选一评测基准 EduMathBench，二是编写多模型评测与统计程序，用于测试六家国产大模型在纯文字解题、带图解题、条件改写和开启轻度思考时的表现。整体上，上游通过爬虫与既有题库汇总至本地 SQLite，经文本清洗、公式图转文字、变式构造、六组复核和去重分集后冻结为 1,800 题；下游在文件层面把只含题面的 `inputs/*.jsonl` 与标准答案 `answers/*.jsonl` 隔离，推理程序只接触输入文件，评分程序单独离线读取答案表，确保过程可复现。

---

## 第 4 页：题库规模与划分

### 上屏内容
![图 2 题库规模与划分图](ppt_figures/ppt_fig2_dataset.png)

- 全库共 1,800 题，七至九年级各 600 题（每级 500 公开原题 + 100 纯文变式）。
- 覆盖五大模块；按人教版进度，七年级不设函数、九年级数与式并入综合考查。
- `dev` 占 150 题（含 `debug` 100 题、无变式），`test` 占 1,650 题（含全部 300 对母变式与 248 道带图题）。

### 演讲者备注
从图 2 可以看到全库的结构划分。1,500 道公开原题中，基础、中等、困难分别为 600、600、300 题，其中 260 题含解题必需原图、1,240 题为纯文字；300 道变式均为纯文字题，难度分布为 120、121、59。分集时以题族为单位隔离：开发集 `dev` 共 150 题，每年级 50 题，不含变式，供调试和核验；正式测试集 `test` 共 1,650 题，包含 1,350 道原题和全部 300 道变式，母题与对应变式均留在测试集内，避免跨集泄露。

---

## 第 5 页：原题采集与数据库存储

### 上屏内容
- 1,500 道公开原题由 1,137 道新采题（牛题库 1,105、菁优 32）与 363 道既有题合并。
- 静态页用 `urllib`、动态页用 Playwright 留存；`lxml` 按单题卡片提取，防错位和截断。
- 本地 `state.sqlite` 建三表：`pages`（252 页）、`items`（2,142 候选）、`jobs`（245 任务）。

```python
# 程序来源：scripts/rebuild_web_benchmark.py（网页原题采集、SQLite 建库与断点重跑编排程序，第 32–38、78–82 行）
# 功能说明：初始化 pages/items/jobs 三张状态表，重跑时优先读取已保存的本地网页缓存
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
        if path.exists(): return path.read_bytes(), path  # 命中本地缓存，跳过重复请求源站
```

### 演讲者备注
1,500 道公开原题中，1,137 道由采集程序抓取，主要来自牛题库（1,105 道）和菁优网（32 道）；二一组卷网与出卷网在试采中触发每日答案查看额度上限后停止扩采。其余 363 道来自既有已核验网页题库，其中 304 道出自 21 世纪教育网等 8 个公开站点。动态页通过 Playwright 打开本地 Edge 保存渲染后的网页，不导出本地凭据。解析阶段用 `lxml` 锁定每道题的 `q-detail` 卡片，避免缺答案时串题，删除注释节点前先回接紧邻正文防止截断。`state.sqlite` 的 `pages` 表记录原始网页路径和 SHA-256，重跑时由 `cached_fetch` 直接读本地缓存；`items` 表以 `(site, native_id)` 为联合主键去重；`jobs` 表记录分页进度。单题解析见 `scripts/site_crawler/edumath_crawler.py`（第 115–127、218–232 行）。

---

## 第 6 页：数据清洗与公式图转文字

### 上屏内容
- `question_format.py` 分离公式区与正文区清洗，规范上标、HTML 实体与网站私有公式写法，不误改数学表达式。
- 1,149 张唯一源图中，779 张公式小图（911 处引用）转为标准 LaTeX，移除 5 张空白或装饰图。
- 仅保留 362 张几何/统计图与 3 张原表，带图题由 462 道降至 260 道，并拦截全部答案解析图。

```python
# 程序来源：scripts/convert_question_images_to_text.py（公式图片转写为 LaTeX 文本的题库清洗程序，第 47–58 行）
# 功能说明：将题面中的公式图占位符替换为 LaTeX，并根据是否已在公式区间内决定是否补加 $ 定界符
def replace_markers(text, replacements):
    math_ranges = [match.span() for match in EXISTING_MATH.finditer(text)]  # 扫描已有公式区间
    def replace(match):
        replacement, math = replacements[match[0]]
        if not math:
            return replacement
        if any(start < match.start() < end for start, end in math_ranges):
            return replacement  # 已在 $...$ 内部，直接展开防拼出双美元符
        return f' \u0024{replacement}\u0024 '
    return SOURCE_MARKER.sub(replace, text).strip()
```

### 演讲者备注
网页原题常见混用上标标签、`$$x$$` 误用和网站私有公式写法（如用 `\allequal` 表示全等号），`scripts/question_format.py`（第 13–84 行）先识别 `$...$` 公式区间，只在公式外处理下划线和省略号。初步清洗后有 1,149 张唯一源图（1,283 处引用），检查发现大多数是网页把分式、根式切成的低分辨率公式小图，留作图片既会在纯代数题引入识图误差，也易被接口因尺寸过小拒收。逐一分类后将 779 张公式图回填为 LaTeX（例如牛题库 `1754100` 题选项 D 转为 `$\frac{a+b}{2}$ ×20`），移除 4 张空白占位图和 1 张装饰图，并用 `scripts/review_release_assets.py`（第 84–109 行）拦截答案解析图。代码中的 `replace_markers` 会先检查占位符是否已在 `$...$` 内，避免拼出双美元符破坏格式，完成后全库 9,000 个文本字段通过一致性校验。

---

## 第 7 页：变式题构造、复核与去重

### 上屏内容
- 从测试集选 300 道母题各编 1 道纯文字变式，实质改动数值、几何条件或设问，不靠换人名或重排选项。
- 1,800 题均分为 6 个 300 题复核包（母变同包），完成 397 处字段修订（含 22 题改答案）并剔除 3 道异常题。
- 跨站去重将图占位符替换为图片 SHA-256 并对四选项排序求指纹，内容冲突则直接排除。

```python
# 程序来源：scripts/rebuild_web_benchmark.py（多站点题库整合与跨站去重程序，第 381–389 行）
# 功能说明：将题面图片占位符替换为图片 SHA-256 并对四选项排序，生成抗换链、抗重排的整题指纹
def canonical_content(q, value):
    images = {a.get('placeholder', '[图片:' + a.get('asset_id', '') + ']'): a['sha256']
              for a in q.get('image_assets', []) if a.get('sha256') and a.get('role') not in ('answer', 'solution')}
    for token, digest in images.items():
        value = value.replace(token, '[sha256:' + digest + ']')  # 用图片内容哈希替代占位符
    return site.canonical(value)

def identity(q):
    return hashlib.sha256((canonical_content(q, q['question'])
        + json.dumps(sorted(canonical_content(q, x) for x in q['options'].values()), ensure_ascii=False)).encode()).hexdigest()  # 排序选项后计算整题指纹
```

### 演讲者备注
仅测公开原题难以区分模型是掌握解法还是记住了原题，因此每年级选 100 道共 300 道母题构造纯文字变式；带图母题仅在纯文字可完整无歧义描述条件时才改写，否则更换母题。质量复核由 `scripts/build_ai_review_six.py` 分成 6 包，母题和对应变式固定同包，并均衡年级、难度、模块和含图数（每包约 103–104 题含图）；`scripts/merge_review_feedback.py` 校验哈希后回收修订，共修正 397 处字段，剔除条件缺失、统计表缺失、混入生物题 3 道异常题，争议题逐一人工复算定稿。去重代码先将图片占位符转为内容哈希，再排序四选项与题干拼接求 SHA-256，识别跨站换图链或重排选项的重复题；若指纹相同再核对正确答案文字，一致则合并来源，冲突则排除。

---

## 第 8 页：评测引擎流程与盲测隔离

### 上屏内容
![图 3 评测程序流程图](ppt_figures/ppt_fig3_eval_flow.png)

- 推理只读 `inputs/*.jsonl` 并核验哈希，检测到答案或解析字段立即拒跑。
- 极窄图按短边居中补纯白边不缩放（默认 32px，GLM 恢复 30 题补白至 64px）。
- 密钥由 `.env.local` 载入，禁重定向并脱敏存盘，评分由 `score_run()` 离线执行。

### 演讲者备注
评测引擎在代码与文件层面执行严格的盲测隔离：在线推理只加载 `inputs/*_inputs.jsonl`，检查记录中若出现 `answer`、`gold`、`solution` 或 `explanation` 字段立即报错中止。针对部分多模态接口拒绝极窄小图的问题，编码前仅在短边不足的图片四周居中补纯白像素，保持原始图像区域逐字节不变；GLM 正式运行中有 30 道题的 51 张极窄图通过离线补白至 64 像素完成恢复。终答提取采用保守规则，多候选或冲突直接记为 `parse_failure`，不替模型猜题；所有完整请求与响应脱敏写入本地并支持三阶段原子落盘和断点续跑，评分与统计全部在离线阶段读取 `answers/*` 完成。

---

## 第 9 页：统一提示词与请求组装

### 上屏内容
- 统一采用 `emb-choice-v2` 提示词与 16,384 token 输出上限，减少长推导截断和格式误填。
  > 请先简要说明解题依据。最后一行以“最终答案：”开头，冒号后只写一个大写字母（A/B/C/D），不附选项内容、解释或标点。
- `build_request()` 按字段顺序拼接文本与 Base64 图像块，并禁止 `request_extra` 覆盖受保护字段。

```python
# 程序来源：scripts/eval_engine.py（多模态大模型统一盲测评测引擎，第 554–568 行）
# 功能说明：按统一协议组装提示词、题干四选项、图像块与模型参数，并禁止附加参数覆盖受保护字段
def build_request(item: dict, backend: dict, image_blocks: list[dict], *, system_prompt: str = SYSTEM_PROMPT) -> dict:
    text = item["question"] + "\n\n" + "\n".join(f"{key}. {item['options'][key]}" for key in LABELS)
    content = [{"type": "text", "text": text}, *image_blocks] if image_blocks else text  # 按字段顺序挂载 Base64 图像块
    request = {"model": backend["model"],
               "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": content}]}
    if backend.get("temperature", 0) is not None:
        request["temperature"] = backend.get("temperature", 0)
    request[backend.get("output_token_parameter", "max_tokens")] = backend["max_output_tokens"]
    extra = backend.get("request_extra", {})
    if not isinstance(extra, dict) or REQUEST_EXTRA_RESERVED.intersection(str(key).lower() for key in extra):
        raise EvaluationError("request_extra contains protected request fields")  # 拦截受保护请求字段被覆写
    request.update(copy.deepcopy(extra))
    return request
```

### 演讲者备注
完整版 `emb-choice-v2` 提示词原文为：“请先简要说明解题依据。最后一行以‘最终答案：’开头，冒号后只写你实际选中的一个大写字母（从 A、B、C、D 中选一个）。答案标签只出现一次，正文不要使用任何答案标签。最后一行不要附选项内容、解释、标点或第二个字母。”设定 16,384 输出上限是为了避免模型在难题或开启思考时因输出上限过短被截断。`build_request` 按题干和选项出现顺序附带图片位置说明与图像块，再统一注入模型名称、温度和思考参数，同时检查 `REQUEST_EXTRA_RESERVED` 防止配置误覆写核心字段。

---

## 第 10 页：六家国产模型配置与实验设计

### 上屏内容
| 模型（配置标识） | 思考模式 | 温度设置 | 运行范围 |
|---|---|---|---|
| `doubao-seed-2-1-lite-260915` | 主测关闭，对照开 `low` | `0` | 1,650 题主测 + 300 题对照 |
| `qwen3.8-flash` | 主测关闭，对照开 `low` | `0.6`（平台推荐） | 1,650 题主测 + 300 题对照 |
| `deepseek-flash` | 主测关闭，对照开 `low` | `0`（开思考省略） | 1,650 题主测 + 300 题对照 |
| `glm-5.3-flash` | 强制开启 `low` | `0` | 1,650 题主测（补白恢复 30 题） |
| `MiniMax-M3.1-Flash` | 自适应 `low` | 固定 `1`（省略字段） | 1,650 题主测 |
| `kimi-k3` | 请求 `low` | 固定 `1`（省略字段） | 485 题后因成本中止留档 |

- 六家配置统一采用 `emb-choice-v2` 与 16,384 上限，正式实验共发出 9,854 次请求。
- 针对支持思考开关的前三家模型，固定种子抽取 300 题（90 对母变式、60 题带图、77 题困难），对照关闭与开启 `low` 档。

### 演讲者备注
正式评测覆盖六家国产轻量多模态模型，配置位于 `config/formal_v04_16384/`。豆包、千问、DeepSeek 支持显式开关思考模式，因此主测统一关闭思考，并在 300 题子集上加测 `reasoning_effort=low` 对照；300 题对照集由 `scripts/formal_eval_v04.py`（第 62–100 行）按固定种子 `20261119` 生成 `test300.json`，关闭组复用主评测答卷。GLM 强制开启 `low` 档，MiniMax 为自适应 `low` 档，Kimi 按 `low` 档请求；温度按各平台约束设置。Kimi 运行至第 485 题时估算费用已达 18.45 元，按预算控制中止并单独留档，不参与完整排名。含前期预检总计发出 10,072 次请求，在 11,500 次总限额内。

---

## 第 11 页：主评测总体成绩与图文落差

### 上屏内容
![图 4 主评测成绩与图文对比图](ppt_figures/ppt_fig4_main_results.png)

- 豆包 2.1 Lite 主正确率 98.06%（1,618/1,650）居首，仅 1 题超时。
- 千问（45 次）与 MiniMax（39 次）断连均在统计模块；剔除后千问有效准确率 98.62% 最高。
- 无图题五家达 94.0%–98.9%，加入原图后下降 5.3–14.3 个百分点，几何带图最低（80.8%–91.8%）。

### 演讲者备注
主评测在 1,650 题测试集上采用双口径统计：主正确率以全部已尝试题数为分母（超时、传输错误和解析失败均计错），有效答卷准确率以成功解析出唯一 A–D 字母的答卷数为分母。从左图可以看到，仅看主正确率容易误判千问（95.27%）和 MiniMax（92.85%）的数学水平：核查逐题日志发现，千问 45 次 `transport_error` 和 MiniMax 39 次 `transport_error` 全部发生在顺序执行末尾的“统计与概率”模块；剔除传输故障后，千问和 MiniMax 在该模块有效作答的正确率分别为 97.63%（165/169）和 96.57%（169/175）。右图则清晰显示出带图题是轻量多模态模型的共同短板。

---

## 第 12 页：主评测效率与成本汇总

### 上屏内容
| 模型 | 思考设置 | 主正确率 | 有效准确率 | 中位 / P95 耗时 | 估算费用 |
|---|---|---:|---:|---:|---:|
| 豆包 Seed 2.1 Lite | 关闭 | **98.06%** | 98.12% | 3.27s / 8.49s | 1.75 元 |
| Qwen3.8-Flash | 关闭 | 95.27% | **98.62%** | 5.45s / 25.46s | 2.60 元 |
| DeepSeek Flash | 关闭 | 94.79% | 94.96% | **1.42s / 2.50s** | 2.24 元 |
| GLM-5.3-Flash | 强制 low | 94.55% | 94.66% | 2.95s / 14.13s | **0.87 元** |
| MiniMax M3.1 Flash | 自适应 low | 92.85% | 95.16% | 3.49s / 23.98s | 2.82 元 |
| Kimi K3（485 题中止） | 请求 low | 97.73% | 97.93% | 8.04s / 27.02s | 18.45 元 |

- DeepSeek 关闭思考时延迟最低（中位 1.42s，P95 2.50s），总消耗 51.67 万 Token。
- GLM 全量估算费用最低（0.87 元，50.76 万 Token），有效覆盖率 99.88%。
- 豆包在精度、稳定性和成本（1.75 元）之间最均衡；Kimi 单价偏高未跑完全量。

### 演讲者备注
补充各模型在 1,650 题上的有效答卷数和 Token 消耗：豆包 1,649 份有效、117.90 万 Token；千问 1,594 份有效、117.01 万 Token；DeepSeek 1,647 份有效、51.67 万 Token；GLM 1,648 份有效、50.76 万 Token；MiniMax 1,610 份有效、112.56 万 Token；Kimi 在 485 题中拿到 484 份有效答卷、消耗 28.22 万 Token、按公开单价估算 18.45 元。可以看到，不考虑偶发传输断连时，豆包与千问位于第一梯队，DeepSeek 与 GLM 则在速度和成本上各有优势。

---

## 第 13 页：分模块与难度成绩对比

### 上屏内容
| 分组（题数） | 豆包 2.1 Lite | Qwen3.8-Flash | DeepSeek Flash | GLM-5.3-Flash | MiniMax M3.1 |
|---|---:|---:|---:|---:|---:|
| 数与式（333） | 98.50% | **98.80%** | 96.70% | 97.90% | 94.59% |
| 方程与不等式（380） | 98.68% | **99.47%** | 96.58% | 95.79% | 97.11% |
| 函数（329） | **99.09%** | 98.78% | 96.05% | 94.83% | 94.83% |
| 几何（394） | **95.18%** | **95.18%** | 89.59% | 89.85% | 93.15% |
| 统计与概率（214） | **100.00%** | 77.10%* | 96.26% | 95.33% | 78.97%* |
| 基础（654） | **98.62%** | 95.72% | 95.87% | 96.33% | 94.04% |
| 中等（656） | **98.02%** | **98.02%** | 95.27% | 94.51% | 93.45% |
| 困难（340） | **97.06%** | 89.12% | 91.76% | 91.18% | 89.41% |

- 数与式、方程与不等式、函数三个代数模块普遍在 95%–99.5% 之间。
- 排除统计模块尾部断连（*）后，几何是五家共同最低项，DeepSeek 与 GLM 均低于 90%。
- 困难题拉开梯度：豆包保持 97.06%，其余四家落在 89%–92%。

### 演讲者备注
表内标星项受千问（45 次）与 MiniMax（39 次）尾部传输错误影响，剔除断连后两者在统计与概率模块的有效正确率分别为 97.63% 和 96.57%。分年级表现方面（每年级 550 题）：七年级五家在 95.64% 至 98.55%（千问 98.55% 最高）；八年级在 93.45% 至 97.64%（豆包 97.64% 最高）；九年级受统计模块断连影响，千问与 MiniMax 表面为 90.36% 和 88.36%，其余三家为豆包 98.55%、DeepSeek 95.09%、GLM 94.00%。总体上看，基础和中等题差距不大，主要区分度出现在几何和困难题。

---

## 第 14 页：纯文原题与母变式配对对比

### 上屏内容
| 指标（样本量） | 豆包 2.1 Lite | Qwen3.8-Flash | DeepSeek Flash | GLM-5.3-Flash | MiniMax M3.1 |
|---|---:|---:|---:|---:|---:|
| 全部原题（1,350） | **97.70%** | 94.96% | 94.00% | 94.00% | 92.74% |
| 纯文字原题（1,102） | **98.64%** | 96.19% | 96.55% | 96.37% | 94.19% |
| 变式题·全纯文（300） | **99.67%** | 96.67% | 98.33% | 97.00% | 93.33% |
| 300 对联合正确率 | **97.67%** | 95.00% | 94.33% | 94.33% | 90.00% |
| 母对时变式仍对 | **99.66%** | 96.94% | 98.61% | 97.59% | 93.75% |
| 母对变错 / 母错变对 | 1 / 6 | 9 / 5 | 4 / 12 | 7 / 8 | 18 / 10 |

- 变式得分表面高于全部原题，是因为 300 题变式全为纯文字，而 248 道带图题全在原题中。
- 将变式与 1,102 道纯文字原题直接对比，正确率处于同一水平，未见明显的“背原题不会变式”现象。
- 300 对配对稳定性上，豆包联合正确率最高（97.67%，母对变错 1 例），MiniMax 母对变错 18 例。

### 演讲者备注
这一页重点检验模型是否存在靠记忆原题刷分的问题。如果直接拿 300 道变式和 1,350 道全部原题比，会产生“变式比原题更容易”的错觉，实际原因是 248 道带图题全部在原题里，拉低了原题均分。控制为纯文字口径后，300 道变式与 1,102 道纯文字原题表现接近。进一步按 300 对母变式逐对检查：豆包在母题答对条件下变式保持率达 99.66%（仅 1 例母对变错），DeepSeek 为 98.61%（4 例），GLM 为 97.59%（7 例），千问为 96.94%（9 例），MiniMax 为 93.75%（18 例）。

---

## 第 15 页：轻度思考模式对照实验（300 题）

### 上屏内容
![图 5 300 题轻度思考对照图](ppt_figures/ppt_fig5_thinking_contrast.png)

| 模型 | 关闭 → 开启 | 错变对 / 对变错 | 90 对联合 | 总 Token（万） | 费用（元） |
|---|---|---:|---:|---:|---:|
| DeepSeek Flash | 95.00% → **99.33%** | 14 / 1 | 95.56% → **100%** | 11.09 → 22.93 | 0.51 → 1.41 |
| 豆包 2.1 Lite | 98.00% → 99.00% | 5 / 2 | 96.67% → 98.89% | 25.84 → 39.80 | 0.37 → 0.75 |
| Qwen3.8-Flash | 97.33% → 97.33% | 6 / 6 | 97.78% → 95.56% | 23.68 → 25.20 | 0.53 → 0.56 |

- DeepSeek 增益最显著（+4.33 个百分点，95% 置信区间严格大于 0），困难题 +10.4、带图题 +15.0 个百分点，但 P95 耗时与费用明显上升。
- 豆包基线已达 98%，开启后置信区间跨零且 P95 拉长至 31.49s；千问难图题改善但常规题改错（6 进 6 出，净变化 0）。

### 演讲者备注
在固定 300 题对照集上，开启 `low` 档轻度思考的收益高度分化。DeepSeek Flash 提升最突出，总体从 95.00% 升至 99.33%（提高 4.33 个百分点，95% 置信区间为 `[+1.92, +7.07]`），14 题改对且仅 1 题改错；其中困难题从 68/77 升至 76/77（提高 10.39 个百分点），带图题从 50/60 升至 59/60（提高 15.00 个百分点），这两组均无改错，90 对母变式全部答对，但总 Token 翻倍、P95 延迟从 2.70s 升至 11.92s、费用从 0.51 元增至 1.41 元。豆包关闭模式基线已高，开启后提高 1.00 个百分点（95% 置信区间 `[-0.67, +2.90]` 跨零），而 P95 时延从 10.63s 增至 31.49s、费用翻倍。千问在困难题（+3.90 个百分点）和带图题（+5.00 个百分点）多做对 3–4 题，但在部分常规纯文字题上改错，净变化为 0.00 个百分点，耗时与 Token 变化不大。

---

## 第 16 页：完整案例：第 60 题全流程演示

### 上屏内容
![图 6 第 60 题案例对比图](ppt_figures/ppt_fig6_case60.png)

- 七年级几何困难题（`1754094`）保留 5 张必需网格图划入 `test`，标准答案为 D。
- 豆包、千问、DeepSeek 均推出同底看高，但误将仍在 $AD$ 与 $BC$ 间的 A 判作外侧；GLM 误选 B。
- MiniMax 与 Kimi 建格点坐标算得 $BC: x+y=9$，代入 $|x+y-9|>4$ 选对 D；坐标代数化可规避斜向识图误差。

### 演讲者备注
以第 60 题（`EMB-P-WEB2-TIKU-1754094`）串起一道题的全流程。第一步，爬虫从牛题库抓取原题并存入 `state.sqlite`，题目在斜置网格给出平行四边形 $ABCD$（$E$ 在 $AD$ 上），要求从四张网格图中选出满足 $S_{\triangle FBC} > S_{\triangle EBC}$ 的点 $F$。第二步，图片分类确认 5 张网格图全部为解题必需图，保留题干图 `[图1]` 和四个纯图选项 `见选项A配图[图2]` 至 `见选项D配图[图5]`。第三步，评测引擎按顺序发送文本和 5 张 Base64 图像。查看原始输出日志可见，豆包、千问和 DeepSeek 都正确写出了同底 $BC$ 面积更大等价于点 $F$ 落在直线 $AD$ 远离 $BC$ 外侧的几何依据，但视觉上把选项 A 位于 $D$ 右上方的格点误判为外侧；GLM 选了内部点 B。MiniMax 则以网格左上角为原点读出 $A(1,4)$、$B(2,7)$、$C(5,4)$、$D(4,1)$、$E(3,2)$，推得直线 $BC: x+y=9$ 与条件 $|x+y-9|>4$，逐图代入得出正确答案 D（Kimi 同样选对 D）。第四步，导出课程 JSON 时，`[图1]` 至 `[图5]` 转为 Markdown 相对图链并通过逆向比对校验。

---

## 第 17 页：按课程模板导出与核对

### 上屏内容
- 按 `question.template.json`（v1.0.0）导出 1,800 题与 365 张唯一原图至 JSON 提交包目录。
- `[图n]` 转为相对图链 `![图n](images/<sha256>.ext)`；保留原题/变式溯源，缺失项填 `null` 并记 `issues`。
- `validate_export()` 逆向还原图链逐字段核对冻结输入，365 图哈希与跨集隔离零误差通过。

```python
# 程序来源：scripts/export_json_submission.py（课程模板 JSON 提交包导出与一致性校验程序，第 245–255 行）
# 功能说明：将导出记录中的 Markdown 图链逆向还原回原占位符，逐字段比对冻结题库以核验零误差
fields = {'question': r['question'], **{f'options.{k}': v for k, v in r['choices'].items()}}
original = items[i]
require(len(m['assets']) == len(original['image_assets']), f'{i}: asset count differs')
for a, source in zip(m['assets'], original['image_assets'], strict=True):
    field = 'question' if a['role'] == 'question' else f"options.{a['choice_id']}"
    require(field == source['field'] and image_hashes.get(a['path']) == source['sha256'], f'{i}: asset binding differs')  # 核验图片绑定关系与 SHA-256
    link = f"![{a['caption']}]({a['path']})"
    require(fields[field].count(link) == 1, f'{i}: linked image was lost or repeated')
    fields[field] = fields[field].replace(link, source['placeholder'], 1)  # 逆向还原回原 [图n] 占位符
require(fields == {'question': original['question'], **{f'options.{k}': v for k, v in original['options'].items()}},
        f'{i}: text differs from frozen inputs after reversing image links')  # 确认还原后与冻结题库完全一致
```

### 演讲者备注
`scripts/export_json_submission.py` 将 1,800 题和 365 张唯一原图（对应 366 次引用）导出至 `deliverables/EduMathBench_JSON提交版/`，目录包含 `questions.jsonl`、`images/`、划分名单 `splits/*.txt` 以及汇总清单 `manifest.json`。转换时 `img_url` 优先取首张题干图，无题干图时取首张选项图；原题的 `metadata.source.type` 标为 `website`，变式标为 `synthetic` 并在 `extensions.parent_source` 保留母题完整溯源；无法核实原卷名或年份的记录统一填 `null` 并在 `metadata.quality.issues` 中说明。导出的校验逻辑通过 `validate_export()` 把每条记录里的 Markdown 图链逆向替换回原 `[图n]` 占位符，再与冻结输入 `inputs/all_inputs.jsonl` 逐题逐字段比对，同时核查 365 张图片 SHA-256 和 1,800 个题族的跨集隔离性，确保导出过程零文本丢失、零图片错位。
