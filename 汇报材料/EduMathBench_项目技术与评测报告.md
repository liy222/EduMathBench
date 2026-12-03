# EduMathBench 项目技术与评测报告

**项目定位**：中文初中数学四选一基准构建、多模态评测流水线与国产大模型实测分析  
**最终数据集规模**：1,800 道题（1,500 道公开原题 + 300 道母题变式；260 道含必要原图，1,540 道纯文字）  
**正式评测范围**：1,650 题正式测试集主评测（5 家完整 + 1 家部分）+ 300 题低强度思考开关配对对照  

---

## 一、项目概述与系统总体架构

为了准确评估大语言模型在中文初中数学选择题上的解题精度、多图理解能力、条件扰动稳健性以及开启轻度推理后的性能—代价权衡，我们构建了 **EduMathBench** 评测基准与配套工程流水线。最终定稿的数据集共包含 **1,800 道四选一单选题**（七、八、九年级各 600 题），覆盖“数与式、方程与不等式、函数、几何、统计与概率”五个知识模块，并按开发集（`dev`，150 题，其中 100 题划为调试子集 `debug`）与正式测试集（`test`，1,650 题）物理隔离，全部 300 对母题—变式及关联题族统一锁定在测试集内。

整个工程从底向上分为**数据采集与持久化、清洗文字化与变式校验、联合配额选题与防泄漏分集、多模态评测与标准化交付**四层（见图 1）。每一层均以“**原始证据可回溯、输入答案物理隔离、关键结果可离线复算**”为设计原则：爬虫网页快照存入 SQLite，公式与文本清洗保留原始输入摘要，配额与分集通过图论和动态规划精确求解，评测请求与计分程序严格解耦。

![图 1 EduMathBench 端到端系统架构与核心数据流](report_figures/fig1_system_architecture.png)

表 1 给出了最终题库在“年级 × 知识模块”与暂定难度上的配额分配（人教版初中数学常见知识进阶口径：七年级不设“函数”，九年级“数与式”归入方程与函数综合考查，故这两格配额为 0）。

| 知识模块 | 七年级（原题 / 变式） | 八年级（原题 / 变式） | 九年级（原题 / 变式） | 模块合计（原题 / 变式） |
|---|---:|---:|---:|---:|
| 数与式 | 200 / 40 | 100 / 20 | 0 / 0 | 300 / 60 |
| 方程与不等式 | 150 / 30 | 150 / 30 | 50 / 10 | 350 / 70 |
| 函数 | 0 / 0 | 100 / 20 | 200 / 40 | 300 / 60 |
| 几何 | 100 / 20 | 100 / 20 | 150 / 30 | 350 / 70 |
| 统计与概率 | 50 / 10 | 50 / 10 | 100 / 20 | 200 / 40 |
| **合计** | **500 / 100** | **500 / 100** | **500 / 100** | **1,500 / 300** |

在难度构成上，1,500 道原题为基础 600 道、中等 600 道、困难 300 道（260 道带图、1,240 道纯文字）；300 道变式全部为纯文字题，实际难度为基础 120 道、中等 121 道、困难 59 道。

---

## 二、网页原题采集与本地持久化解析

### 2.1 题源构成与双通道抓取策略

最终入库的 1,500 道原题中，1,137 道由自动化网页爬虫抓取，其余 363 道沿用经核验的既有网页题库（其中 304 道源自 21 世纪教育网资源页，其余来自另外 7 个公开教育站点）。爬虫部分重点调研并实测了四个在线题库平台（见表 2），最终从牛题库与菁优网完成主采，而二一组卷网与出卷网因在试采中触发每日答案查看额度限制，我们主动暂停了这两站的批量扩采并保留完整访问日志。

| 目标站点 | 抓取模式 | 独立候选题数 | 结构与资源合格数 | 最终入库数 | 站点特性与处置 |
|---|---|---:|---:|---:|---|
| 牛题库 | Python HTTP 直接抓取 | 2,042 | 1,487 | 1,105 | 公开列表页与题目卡片直接包含完整文字答案，为主力题源 |
| 菁优网 | Playwright 复用已登录 Edge 会话 | 40 | 32 | 32 | 需常规登录态获取完整试题与解析区 |
| 二一组卷网 | Playwright 登录会话采集 | 30 | 14 | 0 | 试采触发每日答案查看额度上限，按站点规则停采 |
| 出卷网 | Playwright 登录会话采集 | 30 | 16 | 0 | 同上，试采验证适配器可用后即停止扩量 |

采集端根据页面渲染方式采用双通道实现：纯静态列表与详情页由 `scripts/site_crawler/edumath_crawler.py` 通过标准库 `urllib` 请求，动态渲染或需要正常登录态的页面由 `scripts/site_crawler/capture_logged_in.mjs` 驱动本地 Edge 浏览器打开并保存渲染后的 DOM（不提取或导出本地凭据），两路原始网页统一交给 `lxml` 执行确定性解析。

### 2.2 卡片隔离与 HTML 解析防截断设计

在线题库的一个典型坑是**同页多题干扰**：同一列表页上有多张题目卡片，如果直接按全文正则搜“答案：”，当第二道题恰好没有答案时，正则表达式就会越界匹配到上一题或下一题的答案，造成隐蔽的错题标注。另一个常见陷阱发生在 `lxml` 处理 HTML 注释时：网页源码里经常夹杂类似 `<!--站点标识-->` 的注释节点，而 `lxml` 把注释后面紧跟的文本存放在 `comment.tail` 属性里。若直接调用 `parent.remove(comment)` 删掉注释节点，跟在它后面的半句题干也会一起被静默删掉。

为此，我们在 `scripts/site_crawler/edumath_crawler.py` 中首先按题卡根节点 `q-detail` 隔离每道题的作用域，并在删除非元素节点（注释）前显式回接 `tail` 文本，同时剥离 `script`、`style`、`input` 和 `display:none` 等隐藏元素，防止从表单或隐藏区误取内容；对内嵌的 MathML 与 MathJye 分数排版节点则递归转为标准 LaTeX 命令：

```python
# 来源：scripts/site_crawler/edumath_crawler.py（第 115–127、218–232 行）
    for item in list(el.iterdescendants()):
        if not isinstance(item.tag, str):
            parent = item.getparent()
            if parent is not None:
                # 在 lxml 中，注释节点后的紧邻文本保存在 comment.tail；直接 remove 会连带丢失题干
                previous = item.getprevious()
                if previous is None:
                    parent.text = (parent.text or "") + (item.tail or "")
                else:
                    previous.tail = (previous.tail or "") + (item.tail or "")
                parent.remove(item)
            continue

if site == "tiku":
    card = first(tree, "q-detail")
    if card is None:
        raise ValueError("未找到牛题库题目节点")
    native = next((x.get("id")[1:] for x in card.xpath('.//*[@id]') if re.fullmatch(r"p\d+", x.get("id", ""))), "")
    r = base_record(site, native, url, filters, raw_path)
    r["question"] = readable(first(card, "card-text"), url, "question", r["image_assets"])
    for letter, option in zip("ABCD", nodes(card, "col-xl-6")):
        r["options"][letter] = re.sub(r"^[A-D][、．.\s]+", "", readable(option, url, "option_" + letter, r["image_assets"]))
    footer = readable(first(card, "card-footer"), url, "metadata", [])
    match = re.search(r"答案\s*[:：]\s*([A-D])", footer)
    r["answer"] = match[1] if match else ""
```

### 2.3 SQLite 断点状态库与离线复现

为了避免规则调整后反复请求源站，调度器 `scripts/rebuild_web_benchmark.py`（第 32–38、78–89 行）把采集过程持久化到工作数据库 `data/benchmark_web_v0.2/state.sqlite`，拆成三张表分离管理“网页”与“题目”：

- `pages` 表以 `url` 为主键，记录网页原件相对路径 `raw_path`、字节 SHA-256 与抓取状态（共保存 252 份网页快照）；
- `items` 表以 `(site, native_id)` 为联合主键，即便同一道题出现在多个知识点筛选页下，也只会入库一条候选（共归档 2,142 条独立候选题）；
- `jobs` 表以任务 URL 为主键记录分页采集进度（共 245 个任务）。

每次抓页先经过 `cached_fetch()`：只要本地 `raw_path` 文件存在且状态为 `saved`，就零网络开销直接读取本地 HTML 字节。这一设计让整套网页解析、判重与选题流程都能在完全断网环境下实现确定性复现。

---

## 三、题面规范化、公式图片文字化与图像资产绑定

### 3.1 文本排版与 LaTeX 符号统一

网页原题的公式写法五花八门：同一道题里既有 Unicode 上标 `²`，也有 `<sup>2</sup>` 标签，还有平台自定义的 `\allequal`、`\overparen` 宏，甚至把行内单个字母包在 `$$x$$` 里。如果直接送给前端或评测模型，不仅会导致 KaTeX 渲染报错，还会破坏跨来源去重的准确性。

`scripts/question_format.py`（第 13–84 行）实现了可追溯的文本规范化器 `normalize_text()`：
1. 将 `\textless`、`\textgreater`、`\textbar`、`\overparen` 以及非标全等符号统一替换为标准 LaTeX/ASCII 表达；
2. 把只含数字和加减号的 `<sup>` 标签转为 Unicode 上标，解码 HTML 实体，并将行内误用的 `$$` 改为 `$`；
3. **区分公式区与纯中文正文区**：先用正则定位所有 `$...$`、`$$...$$`、`\(..\)`、`\[..\]` 数学区间，只对数学区间**外部**的普通正文执行 `\uline` 填空下划线替换与 `\ldots` 省略号替换，防止破坏数学表达式内部原有的省略号或格式命令；同时为整道题保留 `source_input` 原文与 SHA-256 对照。

### 3.2 公式图片文字化：动机与回填算法

在初步清洗后的题库中，我们面临一个棘手的工程问题：许多网页题干和选项并不是纯文本，而是把一个简单的分式 $\frac{a+b}{2}$、根式 $\sqrt{2}$ 或幂指数 $2.10\times10^4$ 切成了十几到几十像素宽的小图片。全库一共出现了 **1,149 张唯一源图（1,283 处引用）**，其中大量都是这种“伪图像”公式碎片。如果不把它们还原成文本，不仅会给原本纯粹考查代数计算的问题引入不必要的视觉识别误差，而且部分多模态接口会直接拒绝尺寸过小的碎片图。

为此，我们设计了系统的“图片分类 + LaTeX 回填”流水线：先由 Pillow 将透明背景合成为纯白底色，以灰度阈值 `< 155` 提取墨迹外接框并统一缩放编目，经人工及辅助核对后将全部 1,149 张唯一图片归档至转写配置 `config/question_image_transcriptions_v0.3.json`，随后由 `scripts/convert_question_images_to_text.py` 执行确定性回填与校验。分类处置统计如下：

- **公式图（`formula`）**：**779 张唯一图片（911 处引用）**全部转为标准 LaTeX 文本写回原占位符位置，例如牛题库 `1754100` 号题选项 D 的 `[图片:bf4f3746f39e11f3]×20`（原图尺寸 28×35 像素）被精确回填为 `$\frac{a+b}{2}$ ×20`；
- **空白/冗余占位图（`blank` / `redundant`）**：移除 4 张空白占位图（5 处引用）和 1 张多余装饰图；
- **必要图形与原表（`figure` / `table`）**：保留真正承载几何结构、坐标系、统计图表的 **362 张图形（363 处引用）与 3 张原表图（3 处引用）**，占位符重编号为 `[图1]`、`[图2]` 等并与字段绑定；对于纯图选项（共 28 题的 112 个选项），规范填为 `见选项X配图[图n]`。

经过文字化处理后，真正需要视觉输入的带图题从 462 道精简为 **260 道（366 处图像引用）**，其余 1,540 道全部成为干净的纯文本题目。回填时有一个关键细节：部分源图片占位符本身就已经处在 `$...$` 公式定界符内部，如果机械地在替换文本两侧再加 `$`，会拼出 `$$...$$` 或嵌套 `$` 导致解析失败。`replace_markers()` 在替换前会先扫描现有公式区间，若占位符落在数学定界符内部则直接内联展开，否则自动补足 `$` 分隔符：

```python
# 来源：scripts/convert_question_images_to_text.py（第 47–58 行）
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

回填完成后，`validate_rows()` 对全部 1,800 题的 9,000 个文本字段（题干 + 四选项）执行逐项审计，确认无任何旧占位符残留、保留图形哈希与原图逐字节一致、CSV 序列化往返无差，且全部 4 套标准答案表与分集 ID 文件在文字化前后保持**逐字节一致**。此外，资产导出模块 `scripts/review_release_assets.py`（第 84–109 行）严格拦截任何 `answer`、`solution`、`explanation` 角色的图片及整题截图，确保只有解题所需的题干图和选项图能进入模型输入。

---

## 四、变式题构造、符号验算与多方复核修订

### 4.1 母题选取与纯文字变式设计

单测公开题难以区分模型是真的掌握了数学推理，还是记住了常见题库原题。因此我们选定 **300 道互不重复的母题**（每年级 100 道，按表 1 的模块配额和接近 40%/40%/20% 的难度分布选取，并排除开发集保护题族），为每道母题各构造 1 道**纯文字变式题**。

构造变式时要求实质性地改动数值比例、几何条件、边界方向或提问对象，同时保留母题的核心知识点与解题逻辑，禁止仅替换人名或打乱选项顺序。对原本带图的母题，仅当所有几何位置与数量关系都能用自然语言无歧义写全时才改为纯文字变式，否则在同格内替换其他母题，避免删图导致条件缺失。

### 4.2 受限 AST + SymPy 符号验算机制

手工编写 300 道数学题和选项很容易出现“多解、无解、端点遗漏或干扰项数值等价”等隐蔽错误。为了在不引入 `eval()` 安全隐患的前提下自动化检查数学严谨性，我们在 `scripts/verify_web_variant_math.py`（第 9–62 行）实现了基于**白名单 AST 解析 + SymPy 符号计算**的验算器。解析器对导入的验算表达式限制长度与 AST 节点数，只放行数值常量、已声明符号、加减乘除乘方（指数绝对值 ≤ 10）、`sqrt`/`abs` 以及比较与逻辑运算符，再根据题型规格自动求全实数解集、判断二次式恒成立判别式、枚举整数参数或计算精确离散概率。

以一次函数与反比例函数交点条件题为例，程序对四个选项的 $(k, b)$ 参数分别联立求解交点并校验全部几何约束：

```python
# 来源：scripts/verify_web_variant_math.py（第 48–62 行）
    if kind=='line_inverse_pair_constraints':
        x=sp.Symbol('x',real=True);slope=expression(s['slope']);matches=[];evidence={}
        for letter,value in s['option_exprs'].items():
            k,b=expression(value)
            roots=sp.solveset(slope*x*x+b*x-k,x,domain=sp.S.Reals)
            if not isinstance(roots,sp.FiniteSet) or len(roots)!=2 or k<=0:continue
            a,z=sorted(roots);ys=[slope*t+b for t in (a,z)]
            def quadrant(t,y):
                if t==0 or y==0:return 'axis'
                return ('I' if y>0 else 'IV') if t>0 else ('II' if y>0 else 'III')
            quadrants=[quadrant(t,y) for t,y in zip((a,z),ys)]
            ok=quadrants==s['quadrants'] and sp.simplify(z-a-expression(s['horizontal_gap']))==0 and sp.simplify(sp.Abs(a)-expression(s['AC_BC_ratio'])*sp.Abs(z))==0
            evidence[letter]={'roots':[str(a),str(z)],'quadrants':quadrants,'satisfies_all_constraints':bool(ok)}
            if ok:matches.append(letter)
        return matches,{'complete_option_coordinate_checks':evidence,'scope':'solve both intersections, check both quadrants, horizontal gap and collinear segment ratio'}
```

这套全条件校验在检查中实际拦截过一类典型隐蔽错误：原构造题要求 $k > 0$ 的双曲线与直线在第二象限相交，但 $k > 0$ 决定了双曲线只存在于第一、三象限，符号求解立刻发现满足条件的实根集为空。最终在全部 300 道变式中，**236 道可直接转化为符号或枚举规格的题目全部通过验证**（零答案冲突），其余 64 道文字描述型或复杂几何题由复核人员独立核对。

### 4.3 均衡分组复核与分歧定稿

为了对全部 1,800 道题做系统质检，`scripts/build_ai_review_six.py`（第 35–57 行）把题库拆成 6 份各 300 题的复核包：硬性规定每对母题与变式必须绑定在同一个复核包中，并在 6 份之间同时均衡年级、难度、知识模块以及带图题阅图量（每包约 103–104 题含图）。

回收六份复核反馈后，`scripts/merge_review_feedback.py`（第 76–99 行）首先校验每条返回记录的 `(dataset_id, batch_id, question_id, input_sha256)` 四元组与原始分包登记表完全匹配，确保不存在张冠李戴或旧版图文错位。汇总共识别出 397 道题的字段修订建议（含 22 题答案更正），隔离了 3 道确认不可用的异常题（枚举条件缺失、统计表缺失、混入生物学科题）。针对反馈中的数学争议，我们逐一做定点推导与程序复算（例如对编号 1492 抛物线变式，联立等高点与实零点判别式 $8c - b^2 \ge 0$ 导出 $-(c-2)^2 \ge 0$，得到唯一解 $(x-4)^2$，纠正原反馈误判并保留正确答案 C；对编号 1420 二次函数平移题修正误改的答案），并对 2 道偏向算术计算的八年级变式重新编写为真正的函数关系题、对 1 道存在跨集近重复风险的变式重新选定测试侧母题编写新题。

---

## 五、去重、联合配额选题与防泄漏分集构建

### 5.1 跨排版与选项重排去重

不同题库网站对同一道中考真题往往有不同的空格、全角标点乃至选项排列顺序。`scripts/rebuild_web_benchmark.py`（第 381–389 行）在判重时先把题干和选项内的图片占位符替换成各自图片的 `sha256` 哈希（保证同一公式图在不同链接下哈希相同），再将四个选项规范化后排序求取整题指纹。指纹命中时，程序并不简单丢弃，而是继续检查两边正确答案字母所指向的**实际文本内容**是否一致：若相同（仅选项重排），则保留主记录并追加附加来源；若答案所指内容矛盾，则标为 `cross_source_answer_conflict` 直接排除。

### 5.2 联合配额的网络流精确求解

复核修订剔除了错科和残缺题后，需要从经过核验的爬虫缓存候选池中补齐 1,500 道原题，同时满足“3×5 年级模块配额”与“600 基础 / 600 中等 / 300 困难”双维度联合约束。如果按常规方法逐格贪心挑选，很容易在前期把某难度的名额占满，导致后面某模块只剩这一难度的题却无名额可用。

我们在 `scripts/review_quota_selector.py`（第 237–260 行）将该问题建模为一个**带强制固定约束的最小代价最大流（Min-Cost Max-Flow）**：
1. 先锁定 **547 道强制保留题**（包括全部 300 道母题、受保护开发集基准题以及既有来源题），从两维目标配额中扣除它们的占用；
2. 构造四层流网络：`源点 S → (年级, 模块) 节点 → 难度节点 → 汇点 T`，每道可选题对应一条从所属 `(年级, 模块)` 指向所属 `难度`、容量为 1 的有向边；
3. **关键边权设计**：令 `addition_cost = required * (len(optional) + 1) + 1`，赋予“未复核的缓存候补题”这一高额边权，而“已复核通过的原题”边权仅取其确定性排序下标 `tie`（远小于 `addition_cost`）。由于任意少补 1 道候补题节省的成本都严格大于所有已复核题排序下标之差的总和，最小代价流在数学上保证**以最小的新增补入量精确填平全部双维配额**。实际运行恰好只从本地缓存补入 **87 题**（同时保留全部 1,413 道可用的已复核原题），零误差闭合 1,500 原题配额。

```python
# 来源：scripts/review_quota_selector.py（第 247–259 行）
    network = _MinCostFlow(sink + 1)
    cell_edges = {cell: network.edge(source, cell_nodes[cell], target) for cell, target in remaining_cells.items()}
    difficulty_edges = {difficulty: network.edge(difficulty_nodes[difficulty], sink, target)
                        for difficulty, target in remaining_difficulties.items()}
    # 少补入一道新题的收益严格大于所有排序微调的总差
    addition_cost = required * (len(optional) + 1) + 1
    question_edges = {}
    for tie, identifier in enumerate(optional):
        cost = tie + (0 if identifier in preferred else addition_cost)
        question_edges[identifier] = network.edge(
            cell_nodes[cell_of(identifier)], difficulty_nodes[by_id[identifier]["difficulty"]], 1, cost
        )
    flow, total_cost = network.run(source, sink, required)
```

### 5.3 并查集题族聚合与 0-1 背包无泄漏分集

为了杜绝“母题在测试集、近重复原题却留在开发集”的数据泄漏，`scripts/build_reviewed_release.py`（第 152–200 行）先通过**并查集（Union-Find）**将以下三类关系传递归并为完整题族：既有历史题族、规范化内容指纹相同、以及去除了数字后长度不少于 35 个字符的长数值模板相同（如“某公司 5 月销售额……求增长率”仅改数字的同模板题）。随后将 300 道变式挂载至母题所属题族。

在划分 `dev` 与 `test` 时，所有含变式母题的题族划为测试集禁选区 `forbidden`，受保护历史开发题族划为必选区 `forced`（两集合相交立即报错终止）。在此基础上，由于同题族可能包含 2 道、3 道甚至更多题目，无法单题切分，程序分年级执行 **0-1 背包动态规划**，整族选入恰好凑足每年级 50 题开发集（注意内层倒序遍历 `list(dp.items())` 状态快照，防止同一题族在单轮循环中被重复累加）：

```python
# 来源：scripts/build_reviewed_release.py（第 184–195 行）
    for grade in [7,8,9]:
        need=50-sum(q['grade']==grade for q in dev);assert need>=0
        choices=[g for fid,g in grouped.items() if fid not in forced|forbidden and {q['grade'] for q in g}=={grade}]
        choices.sort(key=lambda g:(not any(old.get(q['id'],{}).get('split')=='dev' for q in g),rank(g[0]['family_id'])))
        dp={0:[]}
        for group in choices:
            for count,chosen in sorted(list(dp.items()),reverse=True):
                if count+len(group)<=need and count+len(group) not in dp:dp[count+len(group)]=chosen+[group]
            if need in dp:break
        if need not in dp:raise ValueError('Cannot complete protected dev split for grade '+str(grade))
        for group in dp[need]:dev.extend(group);forced.add(group[0]['family_id'])
```

最终形成如图 2 所示的数据格局：`dev` 共 150 题（每年级 50 题，12 题带图、138 题纯文字、0 变式），从中抽出的 `debug` 子集共 100 题；`test` 共 1,650 题（1,350 原题 + 300 变式，248 题带图、1,402 题纯文字）。此外，我们在完全断网环境下通过两次独立构建校验了产物哈希复现一致性，并使用 Playwright 驱动 Edge 浏览器在桌面（1,280px）与移动端（390px）两种视口下对内嵌图片和 KaTeX 字体的离线单文件浏览页 `data/benchmark_web_v0.4_text/完整题库浏览.html` 逐题遍历（累计 3,600 次页面访问、4,056 个公式节点与 732 次图像实例），确认公式渲染错误、图片解码失败、横向溢出与外网请求均为 0。

![图 2 EduMathBench 双维度配额矩阵与题族防泄漏分集设计](report_figures/fig2_quota_and_split.png)

---

## 六、多模态评测引擎与正式评测协议

### 6.1 盲测输入构造与图片白边适配

评测引擎 `scripts/eval_engine.py` 在工程上严格贯彻“输入与答案分离”：运行阶段只允许读取 `data/benchmark_web_v0.4_text/inputs/*_inputs.jsonl`，并在 `load_dataset()` 与 `validate_item()` 中校验文件 SHA-256，只要记录中出现任何 `answer`、`gold`、`solution` 或 `explanation` 字段即报错拒跑；只有独立的离线计分函数 `score_run()` 才会读取 `answers/*_answers.jsonl`。

所有被测模型使用完全一致的提示词协议 `emb-choice-v2`（要求先简要说明解题依据，最后一行以“最终答案：”开头且仅写一个实际选中的 A–D 大写字母，正文禁用答案标签）及 **16,384 token 输出上限**。这样规定主要出于两点工程实测考量：第一，避免部分模型在末尾模仿示例直接照抄“A-D”或输出多行答案标签；第二，留足推理输出余量，防止长几何证明或强思考过程被中途截断。

对于含图题，`build_request()`（第 547–568 行）按题目中出现的字段顺序，在总题干和四选项文本之后依次附加“图片对应字段与占位符说明 + Base64 图像块”数组，使多图题中 `question` 主图与 `options.A`–`D` 选项图精确对齐。针对部分视觉接口拒绝极窄小图的限制，`image_content()` 在编码前检查图片最短边（常规阈值 32 像素；针对 GLM-5.3-Flash 接口在正式运行中因极窄图片（如 225×36 像素）触发请求错误的问题，恢复脚本 `scripts/recover_formal_v04_providers.py` 将未完成题中短边不足 64 像素的图片离线居中补白至 64 像素，共涉及后续 30 道题的 51 张派生图），**只居中填充纯白像素、绝不缩放变形**，并在裁剪回原坐标区域后逐字节比对源图哈希完全一致。凭据由 `scripts/eval_credentials.py` 从本地 `.env.local` 按纯文本载入环境变量，HTTP 客户端显式禁止自动重定向以防授权头泄露，且所有明细落盘前均经 `redact()` 抹除敏感字符串。

### 6.2 三阶段原子落盘、预算预留与断点续跑

大规模批量调用云端 API 不可避免会遇到网络超时、进程中断或限流暂停，因此必须在本地账本设计上同时守住“**绝不丢失付费账目**”和“**绝不因半截脏文件损坏续跑状态**”两条底线。图 3 展示了 `eval_engine.py` 的全链路执行流与三阶段原子提交状态机。

![图 3 多模态评测引擎工作流与三阶段原子落盘恢复机制](report_figures/fig3_eval_pipeline.png)

每次远程请求都按严格顺序跨过三次写盘操作，全部通过 `atomic_write()`（先写同目录临时文件并 `fsync`，再 `os.replace` 替换，遇 Windows 杀毒或索引程序短时占用时自动指数退避重试 12 次）完成，且由目录文件锁 `.run.lock` 禁止并发冲突：

1. **发起请求前先写入预算预留**（第 738–754 行）：生成唯一 `reservation_id` 写入 `run.json` 的 `remote_attempts` 数组，标为 `reserved`。只要调用将要发出，请求额度就已经记账；
2. **收到接口响应后写逐题明细**（第 1008–1031 行）：将完整请求载荷、原始响应 JSON、token 用量与解析状态写入 `items/<id_sha256>.json`，标记 `complete=true`；
3. **最后追加摘要行**（第 1032–1033 行）：将精简索引写入 `predictions.jsonl`。

```python
# 来源：scripts/eval_engine.py（第 744–754 行）
    reservation_id = str(uuid.uuid4())
    metadata.setdefault("remote_attempts", []).append({
        "reservation_id": reservation_id, "item_id": item_id, "attempt": attempt,
        "started_at": utc_now(), "state": "reserved", "total_tokens": None,
    })
    metadata["last_remote_request_started_epoch"] = time.time()
    metadata["budget_usage"] = budget_usage(metadata)
    # 必须在发送网络请求前落盘预留：即使发生断电中断，续跑时仍保留本次请求计数
    write_json(metadata_path, metadata)
    return reservation_id
```

当进程中断后使用 `--resume` 重启时，`execute_run()` 核对账本与明细文件就能精准分流三种状态：明细和摘要都已提交则直接跳过；明细已完整落盘（`complete=true`）但摘要尚未追加则补写摘要并沿用原答卷；只有 `run.json` 预留而无明细的在途调用，标记为 `interrupted_unknown` 并保留预算扣减。在终答提取阶段，`parse_answer()`（第 284–311 行）执行保守提取：做 NFKC 归一化后匹配明确终答标签，要求全文所有标签指向同一 A–D 字母；一旦遇到并列选项（如“A 或 B”）或前后标签冲突，一律记为 `parse_failure`，绝不替模型在中间推导里挑选字母。

### 6.3 正式评测实验配置与思考对照抽样

正式评测在 `runs/formal_v04_16384/` 下由 `scripts/formal_eval_v04_16384.py` 与 `scripts/eval_batch.py` 统一调度六家国产大模型官方接口：

- **主评测（1,650 题 `test` 集）**：`doubao-seed-2.1-lite`、`qwen3.8-flash`、`deepseek-flash` 显式关闭思考；`glm-5.3-flash`、`minimax-m3.1-flash`、`kimi-k3` 遵循其强制/自适应思考接口要求设为 `low` 档（其中千问温度按平台推荐设为 `0.6`，Kimi 与 MiniMax 温度固定为 `1` 并省略温度字段）。
- **思考开关对照（固定 300 题 `config/formal_v04_16384/test300.json`）**：针对支持思考开关的前三家模型（DeepSeek、豆包、千问），关闭组直接复用主评测同题答卷，开启组统一显式传 `reasoning_effort=low` 重新作答。样本由 `scripts/formal_eval_v04.py`（第 62–100 行）固定种子 `20261119` 采用最大余数法抽取，每年级选入 30 个完整母题—变式对与 40 道独立原题，共包含 **90 个完整母变式对、60 道带图题与 77 道困难题**，涵盖 **210 个互不重叠的独立题族**。

```python
# 来源：scripts/formal_report_v04.py（第 81–115 行，节选配对差值与聚类重抽样）
def pair_contrast(items, off, on, answers):
    groups = defaultdict(lambda: [0, 0])
    c = Counter()
    for item in items:
        k = item['id']
        if not attempted(off.get(k)) or not attempted(on.get(k)):
            continue
        old, new = correct(off[k], answers[k]), correct(on[k], answers[k])
        c['off_correct'] += old; c['on_correct'] += new
        c['wrong_to_right'] += not old and new
        c['right_to_wrong'] += old and not new
        bucket = groups[item.get('family_id') or k]
        bucket[0] += int(new) - int(old); bucket[1] += 1; c['matched'] += 1
    return {
        'total': len(items),
        **{k: c[k] for k in ('matched', 'off_correct', 'on_correct',
                             'wrong_to_right', 'right_to_wrong')},
        'accuracy_delta': engine.ratio(
            c['on_correct'] - c['off_correct'], c['matched']),
        'families': len(groups),
    }, groups

def confidence_interval(groups, iterations=5000):
    clusters = [groups[k] for k in sorted(groups)]
    rng = random.Random(SEED)
    estimates = []
    for _ in range(iterations):
        numerator = denominator = 0
        for delta, n in rng.choices(clusters, k=len(clusters)):
            numerator += delta; denominator += n
        estimates.append(numerator / denominator)
    return [percentile(estimates, 0.025), percentile(estimates, 0.975)]
```

在统计推断上，`formal_report_v04.py` 没有把 300 道题当作独立样本做传统检验，而是把同一个 `family_id` 下的母题与变式绑定为一个聚类单元，执行 **5,000 次聚类 bootstrap 重抽样**计算 95% 置信区间，防止母变式内部相关性夸大统计显著性。

运行期间，由于 Kimi 单价及消耗较高，在完成 485 题（474 题答对、有效答卷 484 份）后人工中止并将已保存的 494 次正式请求记录冻结留档；千问主评测在原单模型预留上限处余留 7 道未发变式题，经补充调用后完成全部 1,650 题。整轮正式实验累计发送 9,854 次请求（连同前期开发预检共 10,072 次，均在 11,500 次总授权额度内）。

---

## 七、正式评测结果深度分析与典型错题剖析

### 7.1 总体性能与“推理精度 vs 接口稳定性”拆解

主评测阶段（1,650 题）计分采用双口径：主正确率以全部已尝试题数 `attempted` 为分母（未返回有效字母、超时及传输错误均计错），有效答卷准确率则以成功解析出唯一 A–D 的答卷数 `parsed` 为分母。表 3 与图 4 汇总了五家完整运行模型及 Kimi 部分样本的核心成绩、时延与参考费率估算成本。

| 模型 | 思考设置 | 正确 / 已尝试 | 主正确率 | 有效答卷 | 有效答卷准确率 | 中位 / P95 耗时 | 总 Token（万） | 估算费用（元） |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 豆包 Seed 2.1 Lite | 关闭 | 1,618 / 1,650 | **98.06%** | 1,649 | 98.12% | 3.27s / 8.49s | 117.90 | 1.75 |
| Qwen3.8-Flash | 关闭 | 1,572 / 1,650 | **95.27%** | 1,594 | **98.62%** | 5.45s / 25.46s | 117.01 | 2.60 |
| DeepSeek Flash | 关闭 | 1,564 / 1,650 | **94.79%** | 1,647 | 94.96% | **1.42s / 2.50s** | 51.67 | 2.24 |
| GLM-5.3-Flash | 强制 low | 1,560 / 1,650 | **94.55%** | 1,648 | 94.66% | 2.95s / 14.13s | **50.76** | **0.87** |
| MiniMax M3.1 Flash | 自适应 low | 1,532 / 1,650 | **92.85%** | 1,610 | 95.16% | 3.49s / 23.98s | 112.56 | 2.82 |
| Kimi K3（485 题中止） | 请求 low | 474 / 485 | 97.73% | 484 | 97.93% | 8.04s / 27.02s | 28.22 | 18.45 |

注：上述费用依据各平台公开未缓存按量列表单价按已知用量推算（实际账单以平台结算为准）；Kimi K3 因未跑完完整测试集，仅作部分描述不参与排名。

![图 4 正式测试集（1,650 题）主评测表现与图文模态落差对比](report_figures/fig4_main_accuracy_modality.png)

如果只看主正确率排名，很容易把千问和 MiniMax 偏低的原因归结为“统计题不会做”，但结合逐题状态日志深入拆解后会发现一个关键事实：**稳定性的差距掩盖了真实的纯推理能力排序**：

1. **豆包 Seed 2.1 Lite** 兼具顶尖精度（98.06%）与极高可用性（1,650 题中 1,649 题成功解析，仅 1 次超时），综合表现稳居第一；
2. **Qwen3.8-Flash** 虽然主正确率为 95.27%，但其**有效答卷准确率高达 98.62%（全场最高）**。核查逐题状态记录可知，千问全库共有 56 题未能解析，其中 **45 题全部是集中发生在顺序执行尾部的 `transport_error`（另有 4 次超时、1 次拒答、6 次解析失败）**，且这 45 次传输失败 **100% 落在“统计与概率”模块**；
3. **MiniMax M3.1 Flash** 存在完全相同的现象：全库 **39 次 `transport_error` 同样 100% 集中在“统计与概率”模块**。若剥离网络传输故障，千问与 MiniMax 在统计与概率有效答卷上的正确率分别达到 **97.63%（165/169）** 和 **96.57%（169/175）**，远高于其表面主正确率（77.10% 与 78.97%）；
4. **DeepSeek Flash** 在关闭思考下响应最快（P95 仅 2.50 秒），**GLM-5.3-Flash** 则是成本最低的完整模型（仅 0.87 元，有效答卷覆盖率 99.88%）。

### 7.2 分维度表现与母题—变式鲁棒性

表 4 汇总了五家完整模型在年级、核心模块、难度、模态与题型上的分层准确率，以及 300 个母题—变式对的配对联合指标。

| 评估维度 | 分组（题数） | 豆包 Seed 2.1 Lite | Qwen3.8-Flash | DeepSeek Flash | GLM-5.3-Flash | MiniMax M3.1 Flash |
|---|---|---:|---:|---:|---:|---:|
| **年级** | 七年级（550） | 98.00% | **98.55%** | 95.82% | 96.00% | 95.64% |
| | 八年级（550） | **97.64%** | 96.91% | 93.45% | 93.64% | 94.55% |
| | 九年级（550） | **98.55%** | 90.36%* | 95.09% | 94.00% | 88.36%* |
| **模块** | 数与式（333） | 98.50% | **98.80%** | 96.70% | 97.90% | 94.59% |
| | 方程与不等式（380） | 98.68% | **99.47%** | 96.58% | 95.79% | 97.11% |
| | 函数（329） | **99.09%** | 98.78% | 96.05% | 94.83% | 94.83% |
| | 几何（394） | **95.18%** | **95.18%** | 89.59% | 89.85% | 93.15% |
| | 统计与概率（214） | **100.00%** | 77.10%* | 96.26% | 95.33% | 78.97%* |
| **难度** | 基础（654） | **98.62%** | 95.72% | 95.87% | 96.33% | 94.04% |
| | 中等（656） | **98.02%** | **98.02%** | 95.27% | 94.51% | 93.45% |
| | 困难（340） | **97.06%** | 89.12% | 91.76% | 91.18% | 89.41% |
| **模态** | 无图题（1,402） | **98.86%** | 96.29% | 96.93% | 96.50% | 94.01% |
| | 带图题（248） | **93.55%** | 89.52% | 82.66% | 83.47% | 86.29% |
| | 其中：几何带图（146） | **91.78%** | 88.36% | 80.82% | 81.51% | 85.62% |
| **题型** | 全部原题（1,350） | **97.70%** | 94.96% | 94.00% | 94.00% | 92.74% |
| | 纯文字原题（1,102） | **98.64%** | 96.19% | 96.55% | 96.37% | 94.19% |
| | 变式题·全纯文（300） | **99.67%** | 96.67% | 98.33% | 97.00% | 93.33% |
| **母变配对** | 联合正确率（300 对） | **97.67%** | 95.00% | 94.33% | 94.33% | 90.00% |
| （300 对） | 母对时变式仍对（条件率） | **99.66%** | 96.94% | 98.61% | 97.59% | 93.75% |
| | 母对变错 / 母错变对（对数） | 1 / 6 | 9 / 5 | 4 / 12 | 7 / 8 | 18 / 10 |

*\* 注：Qwen3.8-Flash 与 MiniMax 的九年级及统计与概率成绩受该区段集中 `transport_error`（分别 45 次、39 次）显著拉低。*

表 4 的分层结果反映出三个关键现象：

1. **视觉几何是当前轻量多模态模型的首要短板**：五家模型在纯文字题（1,402 题）上的平均表现已非常成熟（94.01%–98.86%），但只要题目附带几何图形或统计图（248 题），正确率全线下跌 **5.3 至 14.3 个百分点**。在“几何 / 带图”（146 题）这一最核心的视觉子集上，DeepSeek Flash（80.82%）和 GLM-5.3-Flash（81.51%）比各自的无图几何题低出约 13–14 个百分点，反映出基础视觉空间编码仍是限制初中数学自动解题的关键瓶颈；
2. **破解“变式正确率高于原题”的表象**：单独看“全部原题”与“变式题”，五家模型均表现为变式得分高于原题。然而这是因为 **300 道变式题全部为纯文字，而 1,350 道原题集中承载了全部 248 道带图题**。若剥离图像混杂因素，拿 300 道变式与 **1,102 道纯文字原题**直接对比，两者的正确率处于同一水平（豆包 99.67% vs 98.64%、千问 96.67% vs 96.19%、MiniMax 93.33% vs 94.19%），并没有出现明显的“记忆原题、不会做变式”现象；
3. **成对稳定性差异显著**：虽然各家在变式上的总分都不算低，但配对查看同一知识条件下的迁移稳健性时，**豆包**的母变式联合正确率达 **97.67%**（293/300，母对变错仅 1 例），**DeepSeek** 的母对条件保持率达到 **98.61%**（母对变错仅 4 例）；相比之下，**MiniMax** 出现了 18 例“母题答对但改题后答错”，条件保持率降至 93.75%。

### 7.3 思考开关对照实验：谁最受益、代价几何

在固定 300 题（含 90 对母变式、60 题带图、77 题困难）上开展的“关闭 vs `low` 档思考”配对实验结果见表 5 与图 5。

| 模型 | 关闭 → 开启 | 总体差值（95% 聚类 CI） | 错变对 / 对变错 | 困难题增益 (77) | 带图题增益 (60) | 90 题对联合正确变化 | 总 Token 变化（万） | P95 耗时变化 | 费用变化（元） |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek Flash | 95.00% → 99.33% | **+4.33 pp** `[+1.92, +7.07]` | 14 / 1 | **+10.39 pp** | **+15.00 pp** | 95.56% → **100.00%** | 11.09 → 22.93 | 2.70s → 11.92s | 0.51 → 1.41 |
| 豆包 Seed 2.1 Lite | 98.00% → 99.00% | +1.00 pp `[-0.67, +2.90]` | 5 / 2 | +2.60 pp | +5.00 pp | 96.67% → 98.89% | 25.84 → 39.80 | 10.63s → 31.49s | 0.37 → 0.75 |
| Qwen3.8-Flash | 97.33% → 97.33% | 0.00 pp `[-2.29, +2.33]` | 6 / 6 | +3.90 pp | +5.00 pp | 97.78% → 95.56% | 23.68 → 25.20 | 24.94s → 25.69s | 0.53 → 0.56 |

![图 5 固定 300 题思考开关对照：准确率增益与资源代价](report_figures/fig5_thinking_contrast.png)

三个模型对轻度思考模式的响应呈现出三种截然不同的特性：

- **DeepSeek Flash 呈现出最显著的收益**：95% 聚类置信区间 `[+1.92, +7.07]` 严格大于零，14 题纠错且仅 1 题退步。最关键的是，这 +4.33 个百分点的增益高度集中在**困难题（68/77 → 76/77，+10.39 pp，零退步）**与**带图题（50/60 → 59/60，+15.00 pp，零退步）**上，90 对母题—变式更是达到 **100% 联合答对**。相应地，总 Token 消耗约翻倍（主要来自新增 13.49 万个推理 Token），P95 延迟从 2.70 秒增至 11.92 秒；
- **豆包 Seed 2.1 Lite 边际收益递减**：由于关闭模式下基线已高达 98.00%，开启 `low` 档后提升 1.00 个百分点至 99.00%（困难与图题各有 2–3 题改善），统计区间跨零，而 P95 时延从 10.63 秒明显拉长至 31.49 秒，费用翻倍；
- **Qwen3.8-Flash 出现双向翻转抵消**：在困难题（+3.90 pp）和带图题（+5.00 pp）上确有 3–4 题正收益，但同时在部分原本已答对的常规文字题及变式上出现“过度思考”导致改错（6 进 6 出，净变化 0.00 pp），总 Token 与耗时在两种模式下差异极小。

### 7.4 典型错题微观诊断

为了超越宏观百分比、看清模型到底错在哪里，我们从日志中调取了三类最具代表性的真实答题轨迹：

#### 案例一：多图斜向空间定位盲区（第 60 题 `EMB-P-WEB2-TIKU-1754094`）
这是一道七年级几何困难题，也是主评测中引发头部模型集体翻车的典型案例：题干给出网格纸上斜置的平行四边形 $ABCD$（$E$ 在 $AD$ 上），要求在四个各自独立绘出格点 $F$ 的选项配图中，选出使 $S_{\triangle FBC} > S_{\triangle EBC}$ 成立的一项（见图 6）。

![图 6 典型多图错题诊断：第 60 题（七年级·几何·困难）](report_figures/fig6_case60_visual_trap.png)

对照各模型原始作答日志可以看到一个反直觉的细节：**豆包、千问、DeepSeek 三家模型在纯文本几何定理推导上完全正确**：它们都在开头准确写出了“$\triangle FBC$ 与 $\triangle EBC$ 同底 $BC$，面积更大等价于点 $F$ 到直线 $BC$ 的距离大于 $E$（即平行线 $AD$）到直线 $BC$ 的距离，因此 $F$ 必须落在直线 $AD$ 远离 $BC$ 的外侧”。然而在随后比对四张选项图时，这三家不约而同把点 $F$ 落在顶点 $D$ 右上方但**实际仍处于直线 $AD$ 与 $BC$ 之间**的选项 A 看成了“外侧”；GLM 则误选了位于多边形内部的 B。

与之形成鲜明对比的是 **MiniMax M3.1 Flash** 的解题路径：它没有依赖对斜线上下方的模糊视觉印象，而是直接读取网格坐标（在以左上角为原点的坐标系下设为 $A(1,4)$、$B(2,7)$、$C(5,4)$、$D(4,1)$、$E(3,2)$），写出直线 $BC: x+y=9$ 与高线距离 $2\sqrt{2}$，进而把题设条件转化为严格的代数不等式 $|x+y-9|>4$，逐图验证后精准选出处于平行四边形左外侧的正确选项 **D**（Kimi 也独立识别出 $A$ 左侧外侧的格点而选对 D）。这一案例清晰说明，多模态模型在几何图上的瓶颈往往不是“不懂定理”，而是**斜向二维空间相对关系的视觉定位失准**；将视觉坐标显式代数化是克服该错觉的有效手段。

#### 案例二：轻度思考消除“文本推导对、图号选错”的割裂（`EMB-P-WEB2-TIKU-1913413`）
这是一道三视图识别题：俯视图标出四个位置的小正方体堆叠层数（后排 1、3，前排 2、2），四个选项均为对应左视图的方块配图（正确答案 D）。调阅 DeepSeek Flash 在同一题上的两次作答记录可见，无论关闭还是开启思考，它的文本推理核心步骤**几乎一模一样**——都正确推出“左视图共两列，左侧一列最大高度为 3，右侧一列最大高度为 2”。但在关闭思考模式下，模型直接将“左 3 右 2”错误映射到了图 B；而在开启 `low` 档思考后，模型停下来核对了视角前后左右与选项图柱高对应关系，最终选出正确的 D。这一案例直观解释了为什么 DeepSeek 开启轻度思考能在带图题上提高 15.00 个百分点。

#### 案例三：变式扩链暴露跳步推理脆弱性（`EMB-P-WEB2-TIKU-3889808` → `EMB-V-WEB2R2-G9-297`）
该题组考查有限状态逻辑推断（甲、乙、丙轮流打乒乓球，每局两人比赛、一人裁判，无平局，输者下一局当裁判）。在 5 局制的原母题（甲乙各赛 4 局、丙裁判 3 次，问第 2 局输者）中，DeepSeek Flash 顺利推出第 2 局输者必为丙（选 C）。在变式题中，我们将规模略微扩大到 7 局（甲赛 6 局、乙赛 5 局、丙裁判 4 次，问第 4 局输者）。DeepSeek Flash 在关闭思考时虽然列方程正确算出总局数 $N=7$，但在继续分配第 1 至第 7 局连续裁判序列时出现推理跳步，错选了 B；而豆包、千问以及开启思考后的 DeepSeek 均利用“不能连任裁判”与甲仅能任 1 次裁判的约束严密推出唯一正确选项 C。这类“扩步长即失误”的差异只有在母题—变式配对测试中才能被暴露出来。

---

## 八、标准化课程交付、复现入口与局限讨论

### 8.1 课程 JSON 模板导出与双向可逆校验

为对接统一的数据集提交与复用标准，我们通过 `scripts/export_json_submission.py` 将冻结题库与图片转换导出至 `deliverables/EduMathBench_JSON提交版/`（1,800 条 UTF-8 JSONL、365 张唯一原图对应 366 次引用、独立划分名单 `splits/*.txt` 以及汇总校验清单 `manifest.json`）。每条记录对齐 `高考数据集_JSON模板/question.template.json`（v1.0.0）的核心字段，把原先的 `[图n]` 占位符全部转写为标准 Markdown 相对图链 `![图n](images/<sha256>.ext)`，原题与变式分别标注 `metadata.source.type` 为 `website` 或 `synthetic`（同时在 `extensions.parent_source` 保留母题完整溯源）；原卷名称或考试年份无法核实的记录一律按规范填 `null`，并在 `metadata.quality.issues` 中明示。

转换完成后，`validate_export()`（第 233–263 行）执行**逆向文本还原校验**：把每条导出的 JSONL 记录中的所有 Markdown 图链逆向替换回原 `[图n]` 占位符，再与冻结评测输入 `inputs/all_inputs.jsonl` 逐题逐字段比对，同时校验全部 365 张图片 SHA-256 与 1,800 个 `group_id` 的跨集隔离性（校验确认全部 1,800 条有效记录零误差通过）。

### 8.2 项目核心复现入口与目录导航

整套构建、检查、统计复算与数据导出均支持本地离线运行（无密钥不触发外部 API 请求）。表 6 汇总了主要入口命令与项目关键路径导航。

| 功能模块 | 本地执行命令或关键路径 | 实际作用 |
|---|---|---|
| **网页题库离线复现** | `.\运行网页题库流程.ps1 -Mode replay` | 读取 `data/benchmark_web_v0.2/state.sqlite` 与本地 HTML 重算清洗、去重和选题 |
| **题库发布与双次构建验收** | `.\运行评测流程.ps1 -Action verify` | 校验 1,500+300 配额、并查集分集隔离、原图绑定与离线确定性复现 |
| **评测引擎离线自检** | `.\运行评测流程.ps1 -Action self-test` | 使用本地合成夹具验证多图、拒答、截断、解析异常与断点续跑 |
| **文字化数据集重建** | `python scripts/convert_question_images_to_text.py --output tmp/v04_rebuild` | 基于转写映射表由定稿题库重建完整文字化输入集并运行 9,000 字段校验 |
| **正式实验校验与报表复算** | `python scripts/formal_eval_v04_16384.py check`<br>`python scripts/formal_eval_v04_16384.py report` | 离线校验协议与数据摘要一致性；从已有逐题日志重新生成全部 CSV/JSON/SVG 报告 |
| **课程 JSON 提交包导出** | `python scripts/export_json_submission.py` | 导出标准化 `deliverables/EduMathBench_JSON提交版/` 并执行逆向字段核验 |
| **离线全库可视化浏览** | `data/benchmark_web_v0.4_text/完整题库浏览.html` | 单文件离线浏览全部 1,800 题、筛选分集/模块/模态并核查原题与来源 |
| **核心正式报告产出** | `runs/formal_v04_16384/reports/`（`formal_report.json`、`strata.csv`、`parent_variant_pairs.csv`、`thinking_contrast.csv`、`thinking_resources.csv`） | 保存全部正式测试与思考对照的统计数据与案例索引 |

### 8.3 项目局限与改进方向

结合数据构建过程与实测结果，这套评测体系目前还有四处明确局限：

1. **难度分级尚缺学生作答实测校准**：当前“基础 / 中等 / 困难”标签主要依据站点原始难度与数学任务复杂度综合评定，各年级内部难度并非严格 4:4:2 均匀分布，未来如能联合一线中学开展小规模学生作答正确率与耗时采集，可进一步建立经验难度标尺。
2. **变式集暂未涵盖含图几何改编**：出于几何图形重绘一致性与核验成本控制，目前的 300 道变式均为纯文字题，使得母题—变式配对主要检验代数、统计与文字几何条件的抗扰动能力，后续可结合参数化矢量绘图工具（如 TikZ / SVG 脚本生成）补齐含图几何变式。
3. **四选一客观题对过程质量评估不足**：标准单选题评分无法直接刻画模型解题步骤的严谨性或教学解释质量；此外，部分模型在思考模式下容易因推导与最终选项不一致或格式漂移而损失分数，后续可考虑增加分步判分或开放题评测维度。
4. **跨平台参数机制与网络稳定性差异**：受各家官方接口支持现状限制，Kimi、GLM 与 MiniMax 不可完全关闭思考且部分厂商固定温度为 1，因此主评测中关闭组与低强度思考组之间存在固有推理预算差异；同时 Qwen3.8-Flash 与 MiniMax 在主评测尾端出现的集中传输错误也说明，在高并发长周期评测中仍需引入跨时段指数重连与分片容灾调度，才能更纯粹地隔离网络波动与模型能力。
