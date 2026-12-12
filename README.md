# EduMathBench

中文初中数学选择题基准的采集、处理与评测程序。当前题库包含1500道原题与300道助手生成的变式，保留来源及生成/复核记录。

## 下载课程提交版

**[直接下载题库（ZIP，约 2.7 MB）](https://github.com/liy222/EduMathBench/archive/refs/tags/dataset-v0.4-collection.zip)** · [发布页](https://github.com/liy222/EduMathBench/releases/tag/dataset-v0.4-collection) · [仓库内文件](data/collection_submission/)

提交版采用课程《数据集收集模板》的 10 字段格式，包含 1,500 道原题和 300 道变式，七、八、九年级各 600 道。原题中有 363 道沿用的历史题和 1,137 道网页采集题。

解压后，`questions.jsonl` 使用 UTF-8，每行一道题。`images/` 中有 365 张配图。将两者放在同一层即可按相对路径读取图片。

## 全班文字评测与协作

全班评测使用课程组另行发放的训练集、开发集和测试集。这里提供[推理笔记本](notebooks/course_text_eval.ipynb)、[评分程序](scripts/course_round.py)、[独立复算](scripts/course_verify.py)和[联合分析入口](run_analysis.py)。课程原始数据、盲测输入和逐题结果保留在本机。

六位成员在指定分支提交分析模块，经过测试和交叉复核后，由组长使用 **Create a merge commit** 合并。详见[协作、复现和验收说明](docs/team_analysis.md)。

## 仓库内的评测资料

- 最终公式图转文字题库位于 `data/benchmark_web_v0.4_text/`（1,800 题、365 张必要原图）；课程提交版位于 `data/collection_submission/`；早期历史版位于 `data/benchmark_web_v0.3/`。
- 正式评测结果位于 `runs/formal_v04_16384/`（含六家国产模型在 1,650 题主测试集与 300 题轻度思考对照集上的 `predictions.jsonl` 及汇总报告 `reports/`，提示词 `emb-choice-v2`，输出上限 16,384 token）。
- 汇报 PPT、技术报告与配图位于 `汇报材料/`。
- `runs/campaign_1000/` 保存此前基于 v0.3 的六模型开发集实验（900 份答卷，提示词 `emb-choice-v1`，输出上限 8,192 token）。

## 文件

- `scripts/`、`tests/`：爬虫、清洗、公式图转写、结构/数学辅助检查、评测、限次续跑、汇总报告及提交包导出校验程序。
- `data/benchmark_web_v0.4_text/`：最终 1,800 题 JSONL/CSV、无答案输入、独立答案表、365 张必要原图、分集与离线浏览页。
- `data/collection_submission/`：按课程模板导出的 JSONL 和配图。
- `runs/formal_v04_16384/reports/`：正式评测主报告、分模块/难度分层表、母变式配对表与 300 题思考对照表。
- `汇报材料/`：答辩 PPT、技术报告、逐页讲稿及高分辨率配图。
- `config/api_keys.env.example`：空密钥模板。实际运行 API 评测前需在本地配置 `.env.local` 并明确预算上限。

## 本地运行

建议使用本项目实际验证过的Python 3.12环境。

```powershell
python -m pip install -r requirements.txt
python scripts/edumath_web.py eval-self-test
python -m unittest discover -s tests -p test_eval_engine.py
```

双击`data/benchmark_web_v0.3/完整题库浏览.html`可离线浏览。实际API评测需在本机配置密钥、明确预算并主动启用；请勿将`.env.local`提交或发送给他人。爬虫浏览器依赖见`scripts/site_crawler/package.json`，需正常登录并遵循站点访问限制。

## 公开副本与复现边界

本副本对非模型复核者标签匿名化，并整理文档/元数据中的本机路径；题干、选项、答案、分类、稳定题号不变。模型输入JSONL、答案表、分集及必要原图逐字节保留。公开题库与CSV的元数据摘要重新计算，原本地摘要及映射见`public_export.json`。

历史实验报告中的哈希指向实际使用的本地原版；公开版仅改元数据，输入和答案哈希一致。报告不是在公开导出后重新调用模型生成的。云端模型响应不保证再次调用时逐字一致。

旧网页缓存、成员原始反馈附件、浏览器登录资料、密钥及原始模型请求响应未公开。现有公开数据可用于浏览、分析和重新评测；从全部原材料完整重建v0.3仍需要本机留存材料，不能声称仅本仓库即可重建整个采集历史。历史脚本和进度说明见`docs/local_progress_history.md`，部分链接仅在原工作区存在。

代码实现及数据修订有助手协助；变式由助手生成，成员提交与程序/助手修订分别记录。第三方题目与图片保留来源，不另行宣称拥有其版权或替其授予开源许可。本仓库未添加覆盖第三方材料的通用许可证。
