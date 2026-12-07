# 组员评测运行与零命令行 GitHub PR 协作手册

本手册面向负责跑轻量模型、分片验证、错题人工归因标注或文档校对的组员，**不需要背诵 Git 命令**，按以下步骤即可把自己的评测结果和过程数据以独立 PR 提交到 [liy222/EduMathBench](https://github.com/liy222/EduMathBench)（直接计入期末 20% Git 协作排位分）。

---

## 一、如何运行分配给你的模型

### 方式 A：使用免费 Colab T4 / Kaggle T4（推荐，无需本地显卡）
1. 在浏览器打开本仓库一键 Colab 链接：
   `https://colab.research.google.com/github/liy222/EduMathBench/blob/main/notebooks/colab_vllm_eval.ipynb`
2. 右上角 **更改运行时类型 → 选 GPU（T4 或更高）**。
3. 在第 3 个代码块按你认领的 Issue 修改 `MODEL_KEY`（如 `qwen3.5-0.8b`、`qwen3.5-2b`、`qwen3.5-4b`）和 `DATASET_MODE`（全班数据选 `class_all` 或指定分片 `class_shard`），将 `LIMIT` 改为 `0` 表示跑全量。
4. 点击 **代码执行程序 → 全部运行**。
   - 进度会逐题实时保存到你的 Google Drive（`MyDrive/EduMathBench_ClassEval/<任务名>/`）。
   - 如果免费时长中途断连，重新连接后直接再点 **全部运行**，程序会自动跳过已完成题目继续跑，不会丢进度。
5. 跑完后在 Google Drive 对应目录下载生成的 `<任务名>_pr_bundle.zip` 并解压，里面包含：
   - `predictions.jsonl`（逐题预测结果）
   - `run_summary.json`、`run_config.json`（运行摘要与参数配置）
   - `score.json`、`by_dimension.csv`、`item_outcomes.jsonl`（离线判分结果）
   - `spot_check_sample.csv`（30 题随机抽检表）

### 方式 B：本地 8 GB 显存笔记本跑 `Qwen3.5-0.8B / 2B / 4B`
> 注意：8 GB 显存只用于跑 `0.8B / 2B / 4B` 轻量模型；`Qwen3.5-9B`、`Qwen2.5-7B` 基础评测统一由主控在 Colab `bf16` 原精度运行，保证与全班成绩对齐。

1. 安装 Ollama（https://ollama.com）或 llama.cpp，并在本地拉取对应模型启动 OpenAI 兼容端口（Ollama 默认为 `http://127.0.0.1:11434/v1`）。
2. 在本仓库根目录运行：
   ```powershell
   python scripts/class_eval_engine.py `
     --input-file <盲测输入JSONL路径> `
     --config <对应配置文件> `
     --out-dir runs/class_eval/<模型名> `
     --concurrency 4 `
     --retry-failed
   ```
3. 跑完运行离线判分：
   ```powershell
   python scripts/class_scorer.py `
     --predictions runs/class_eval/<模型名>/predictions.jsonl `
     --answers <离线答案JSONL路径> `
     --out-dir runs/class_eval/<模型名>
   ```

---

## 二、人工抽检与错题归因标注

打开 `spot_check_sample.csv`（可用 Excel 或 WPS 打开，注意保存为 UTF-8 CSV），为每道错题填写最后两列：
- `human_error_category`（从以下统一标签选填）：
  - `识图错误`（几何/图表读取偏差）
  - `计算错误`（思路对但算错）
  - `概念/公式错误`（知识点记错或用错定理）
  - `格式不合规`（答对但没按要求格式输出）
  - `多选漏选/多选错选`
  - `填空等价表达`（实际答对但写法与标准答案字面不同）
  - `疑似原题异常`（原题缺图、缺条件或标准答案疑似有误）
- `human_note`：用一句话简短说明出错原因。

---

## 三、零命令行通过 GitHub 网页提交 Pull Request（5 步）

> 请勿上传 `items/` 文件夹或任何 `.env` 密钥文件，只上传上述轻量结果文件。

1. 登录你自己的 GitHub 账号，打开 https://github.com/liy222/EduMathBench。
   - 如尚未加入协作者，先点右上角 **Fork** 到自己账号下；如已是协作者，直接在主仓操作。
2. 进入目标目录（例如 `runs/class_eval/`），点击右上角 **Add file → Upload files**。
3. 把你的模型结果文件（`predictions.jsonl`、`run_summary.json`、`run_config.json`、`score.json`、`by_dimension.csv`、`spot_check_sample.csv`）拖进上传框。
4. 页面下方填写简短提交说明（例如 `eval: submit qwen3.5-0.8b results and 30-item spot check`），**务必选择第二项**：
   - **Create a new branch for this commit and start a pull request**（分支名建议 `eval/你的名字-模型名`）。
5. 点击 **Propose changes → Create pull request**，在 PR 描述里写上 `Closes #<你认领的Issue编号>`，通知组长审核合并即可。
