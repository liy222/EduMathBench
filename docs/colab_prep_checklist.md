# Colab 正式运行前 5 分钟清单

## 第 1 分钟 核对 Gemma 授权

1. 用运行 Notebook 的 Hugging Face 账号登录并打开 [Gemma 模型页](https://huggingface.co/google/gemma-3-12b-it)，按页内要求接受使用协议，确认该账号已有访问权。
2. 在 [Hugging Face Token 设置](https://huggingface.co/settings/tokens) 创建有公开受限仓库读取权限的 Token。保存到你的秘密管理工具。
3. 打开 Colab 左侧钥匙图标，新增名为 `HF_TOKEN` 的 Secret，开启当前 Notebook 的访问权限。预检通过后仍须查看 Gemma 启动日志，模型元数据接口返回 200 与权重文件可下载权限需要分别核对。

## 第 2 分钟 核对数据与结果目录

- `MyDrive/EduMathBench_ClassData/` 放适配包的 `manifest.json`、`inputs/`、`answers/`、`assets/` 和 `reports/`。全量用 `inputs/class_all_inputs.jsonl`，分片从 `inputs/shards/` 选取，判分使用 `answers/class_all_answers.jsonl`。确认 Drive 内路径大小写一致。
- `MyDrive/EduMathBench_ClassEval/` 由 Notebook 创建。模型目录含逐题检查点、`vllm.log` 和 `*_pr_bundle.zip`，`queue_runs/` 下的任务目录含 `queue_status.json`。分片输入发生变化时使用不同的输出目录。
- 核对盲测输入题数、与答案的 ID 对应关系以及图片相对路径。答案只供离线判分。

## 第 3 分钟 核对算力与错峰安排

| 批次 | 推荐卡型 | 建议时间 |
| --- | --- | --- |
| 基础组 `base_a100` | A100 40/80 GB | 第一个有值守的时段，先完成基础评测 |
| 自选组 `self_a100_part1`、`self_a100_part2` | A100 40/80 GB | 拆成两次会话，白天先跑视觉组，下一可值守时段运行含 Gemma 的队列 |
| 重模型 `heavy_g4` | G4 96 GB | 单独预约长时段，避开其他组员的共享资源高峰。若仅获 A100，改选 `heavy_a100_fp8`，单独记录精度 |

在仓库根目录按实际卡型和题数修改以下参数。示例吞吐量是规划值，另留安装、缓存、启动和人工复核时间。查看 Colab 实际额度与费率后再排期。

~~~text
python scripts/preflight_colab_models.py --queue base_a100 --vram-gb 40 --gpu-name A100 --num-items 15000 --offline
python scripts/preflight_colab_models.py --queue self_a100_part1 --vram-gb 40 --gpu-name A100 --num-items 15000 --offline
python scripts/preflight_colab_models.py --queue self_a100_part2 --vram-gb 40 --gpu-name A100 --num-items 15000 --offline
python scripts/preflight_colab_models.py --queue heavy_g4 --vram-gb 96 --gpu-name G4 --num-items 15000 --offline
python scripts/preflight_colab_models.py --queue heavy_a100_fp8 --vram-gb 40 --gpu-name A100 --num-items 15000 --offline
~~~

离线检查 Gemma 时先在当前进程的环境中设置 `HF_TOKEN`。Notebook 会读取 Colab Secrets 并执行在线模型 API 预检。

## 第 4 分钟 设置 Notebook

先用默认 `RUN_MODE="single"`、`MODEL_KEY="qwen3.5-0.8b"`、`DATASET_MODE="smoke_debug_100"`、`LIMIT=20` 冒烟。正式运行设 `RUN_MODE="queue"`、`QUEUE_PRESET` 为上表对应名称、`DATASET_MODE="class_all"`、`LIMIT=0`、`AUTO_SHUTDOWN=True`。自定义顺序时选择 `custom` 并在 `CUSTOM_QUEUE` 填逗号分隔的模型键。

## 第 5 分钟 核对开跑后抽检标准

- 首个模型启动后查看 `vllm.log` 与状态文件，确认模型 ID、卡型与计划一致。查看最先落盘的 5 题，核对 ID、作答格式和错误状态，含图任务至少复核一张图实际载入。
- 每模型结束后核对预测条数与预期、`score.json` 的匹配覆盖和 `spot_check_sample.csv`，四个题型各抽一题，另复核一条异常。纯文模型的图题跳过单独统计。
- `blocked` 表示预检拦截，`failed` 表示运行异常或仍有可重试请求。修复后保持输入、模型和思考设置一致再续跑，最终核对 zip 内七份结果文件及已标注的抽检表。
