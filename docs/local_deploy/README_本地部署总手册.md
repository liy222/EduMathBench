# EduMathBench 本地部署总手册

## 1. 组员分工与硬件

估时栏是每题的规划区间及折算的千题耗时。先以 5 题预检和首批实际题耗时重算总时长，公式为题数 × 平均秒数 ÷ 并发 ÷ 3600。表中按单路计算，预留模型启动与人工复核时间。

| 成员 | 推荐配置 | 负责模型或分片 | 量化策略 | 预估耗时 | 兜底 | 提交分支 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 12 GB 内存，显存 4 GB 或更高可提速 | qwen3.5:0.8b，全班输入 | 显存足时 Q8_0，超限改 Q4_K_M | 2–8 秒/题，0.6–2.2 小时/千题 | Colab T4 或 Kaggle T4×2 | `eval/m1-qwen35-0.8b` |
| 2 | 16 GB 内存，建议 6 GB 及以上独显 | qwen3.5:2b，全班输入 | 显存足时 Q8_0，超限改 Q4_K_M | 3–12 秒/题，0.8–3.3 小时/千题 | Colab T4 或 Kaggle T4×2 | `eval/m2-qwen35-2b` |
| 3 | 16 GB 内存，8 GB 独显，或 T4 | qwen3.5:4b，全班输入 | 显存足时 Q8_0，超限改 Q4_K_M | 4–20 秒/题，1.1–5.6 小时/千题 | Colab T4 或 Kaggle T4×2 | `eval/m3-qwen35-4b` |
| 4 | 优先云端 T4，本地备选 8 GB 独显 | qwen2.5vl:7b，分片 01或 4B 协跑 | 显存足时 Q8_0，超限改 Q4_K_M | 6–30 秒/题，1.7–8.3 小时/千题 | 云端 Ollama 量化或组长安排 L4/A100 | `eval/m4-qwen25-vl-7b` |
| 5 | 优先云端 T4，本地备选 8 GB 独显 | deepseek-r1:7b，分片 02 | Q4 优先 | 10–60 秒/题，2.8–16.7 小时/千题 | 云端 Ollama 量化或组长安排 L4/A100 | `eval/m5-deepseek-r1-7b` |
| 6 | 普通轻薄本，云端 T4，能稳定上传下载 | qwen3.5:0.8b，分片 03（可复验 2B） | 显存足时 Q8_0，超限改 Q4_K_M | 2–12 秒/题，0.6–3.3 小时/千题 | Colab T4 或 Kaggle T4×2 | `eval/m6-verify-and-audit` |

## 2. 安装环境并准备数据

1. 在 GitHub 仓库点 **Code → Download ZIP**，解压到短路径，如 `D:\EduMathBench` 或 `~/EduMathBench`。将组长的适配包完整解压到仓库内 `class_data/`，检查 `inputs/`、`answers/`、`assets/`、`manifest.json`。每次在仓库根目录运行命令。
2. Windows 在 [Python 下载页](https://www.python.org/downloads/) 安装 Python 3.12，勾选 **Add Python to PATH**。下载安装 [Ollama Windows](https://ollama.com/download/windows)，确认通知区 Ollama 已启动。
3. macOS 下载 [Ollama macOS](https://ollama.com/download/mac) 并拖入 Applications，首次打开后按提示安装命令行工具。安装 Python 3.12 后重新打开终端。Linux 用 [Ollama Linux 安装页](https://ollama.com/download/linux) 的步骤。
4. 使用同一个 Python 建环境、装依赖和运行脚本。独立预检只需标准库，正式图题评测所需的 Pillow 随仓库依赖安装。

Windows PowerShell

~~~powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama --version
ollama list
~~~

macOS / Linux

~~~bash
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
ollama --version
ollama list
~~~

5. Windows 若模型盘空间不足，退出托盘 Ollama 后执行下面命令，再从开始菜单重新打开 Ollama。既有模型可重新拉取，旧目录确认无需保留后自行整理。

~~~powershell
New-Item -ItemType Directory -Force D:\ollama_models
[Environment]::SetEnvironmentVariable('OLLAMA_MODELS','D:\ollama_models','User')
~~~

6. 笔记本接电并保持通风。Windows 在 **设置 → 系统 → 电源** 将接电时睡眠改为从不，控制面板的电源选项将接电合盖动作设为不采取操作。Mac 保持开盖，在电池设置启用接电时防止自动睡眠，评测期间可在独立终端执行 `caffeinate -dims`，结束后按 Ctrl+C。

## 3. 官方拉取与魔搭 GGUF

启动 Ollama 后可执行 `ollama pull qwen3.5:0.8b`、`ollama pull qwen3.5:2b`、`ollama pull qwen3.5:4b`、`ollama pull qwen2.5vl:7b` 或 `ollama pull deepseek-r1:7b`，只拉分配的模型。用 `ollama show qwen3.5:0.8b` 查看实际量化，替换为你运行的标签。

网络慢时在 [ModelScope 模型库](https://modelscope.cn/models) 搜索模型全名加 GGUF，核对来源、许可证和文件清单。量化优先 Q8_0，显存不足改 Q4_K_M，同一批次用同一量化；有足够显存且组长安排云端原精度时用 BF16。视觉 GGUF 查明图像投影文件及后端支持情况。下面的 `FROM` 单文件导入完成后先尝试图文探针，视觉探针失败时改用带视觉组件的官方标签。GGUF 文件名应与魔搭页面一致，采用 ASCII 文件名并避免空格。

Windows PowerShell

~~~powershell
.\.venv\Scripts\python.exe -m pip install modelscope
$env:Path = (Join-Path (Get-Location) '.venv\Scripts') + ';' + $env:Path
$RepoId = Read-Host '粘贴魔搭模型页的组织名/仓库名'
$Gguf = Read-Host '粘贴文件列表中的完整 GGUF 文件名'
modelscope download --model $RepoId --include $Gguf --local_dir .\gguf
if (-not (Test-Path -LiteralPath (Join-Path '.\gguf' $Gguf))) { throw '未找到下载的 GGUF' }
("FROM ./gguf/" + $Gguf) | Set-Content -Encoding Ascii Modelfile
ollama create edumathbench-gguf -f Modelfile
ollama list
~~~

macOS / Linux

~~~bash
.venv/bin/python -m pip install modelscope
export PATH="$PWD/.venv/bin:$PATH"
printf '粘贴魔搭模型页的组织名/仓库名：'
read -r repo_id
printf '粘贴文件列表中的完整 GGUF 文件名：'
read -r gguf
modelscope download --model "$repo_id" --include "$gguf" --local_dir ./gguf
test -f "./gguf/$gguf" || exit 1
printf 'FROM ./gguf/%s\n' "$gguf" > Modelfile
ollama create edumathbench-gguf -f Modelfile
ollama list
~~~

用 `-ModelOverride edumathbench-gguf -SkipPull -UseModelScope` 或 `--model edumathbench-gguf --skip-pull --use-modelscope` 运行已导入标签。若团队提供 Ollama 可直接拉取的镜像标签，把该标签配置到环境变量 `EDUMATHBENCH_MODELSCOPE_SOURCE`，并省略 `SkipPull`。记录仓库 ID、实际量化及导入标签。

## 4. 5 题冒烟、全量及断点续跑

以下为组员 1 示例。组员 2–6 用任务卡中的成员号及输入文件。默认冒烟使用仓库内 debug 数据。用 `-SkipPull` 或 `--skip-pull` 可复用本地标签；省略该参数会执行拉取。

Windows PowerShell

~~~powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\local_teammate_run.ps1 -MemberId 1 -Limit 5
.\scripts\local_teammate_run.ps1 -MemberId 1 -InputFile class_data/inputs/class_all_inputs.jsonl -AnswersFile class_data/answers/class_all_answers.jsonl -DatasetRoot class_data -Limit 0 -SkipPull
~~~

macOS / Linux

~~~bash
bash scripts/local_teammate_run.sh --member 1 --limit 5
bash scripts/local_teammate_run.sh --member 1 --input-file class_data/inputs/class_all_inputs.jsonl --answers-file class_data/answers/class_all_answers.jsonl --dataset-root class_data --limit 0 --skip-pull
~~~

先确认文本探针通过，视觉任务还需图文探针通过。检查冒烟输出 5 行、ID 对应及异常，再用实际分片从 5 题扩到 0。断开后重跑同一命令，脚本按输入内容、数据根目录和后端配置定位检查点。评测进行时保留 `items/`，同一输出目录只运行一个进程。

## 5. 无独显时切换至免费云端

### Colab T4

先在 Drive 建 `MyDrive/EduMathBench_ClassData/`，上传组长发出的适配包。打开仓库的 [Colab Notebook](https://colab.research.google.com/github/liy222/EduMathBench/blob/main/notebooks/colab_vllm_eval.ipynb) 并选 GPU T4。0.8B、2B 或 4B 选 `RUN_MODE=single` 和任务卡模型键，先选 `smoke_debug_100`、`LIMIT=5`，再选 `class_all` 或 `class_shard`、`LIMIT=0`，分片填组长指定的 `SHARD_FILE`。断开后同参数重跑，Drive 结果会保留。

Qwen2.5-VL-7B 和 DeepSeek 7B 的原精度配置超过单 T4，免费 T4 上用 Ollama 量化。在新的 Colab Notebook 连接 T4，先执行 `from google.colab import drive; drive.mount("/content/drive")`，然后在新单元运行

~~~bash
%%bash
set -euo pipefail
cd /content
if [ ! -d EduMathBench/.git ]; then
  git clone https://github.com/liy222/EduMathBench.git
fi
cd EduMathBench
python -m pip install -r requirements.txt
if ! command -v ollama >/dev/null; then
  curl -fsSL https://ollama.com/install.sh -o /tmp/install-ollama.sh
  sh /tmp/install-ollama.sh
fi
if ! curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  nohup ollama serve >/tmp/ollama.log 2>&1 </dev/null &
fi
for attempt in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then break; fi
  sleep 1
done
curl -fsS http://127.0.0.1:11434/api/tags
nvidia-smi
~~~

再在新单元执行。组员 5 把编号改为 5，分片改为 `shard_02_of_03_inputs.jsonl`。

~~~bash
%%bash
set -euo pipefail
cd /content/EduMathBench
export EDUMATHBENCH_OUT_ROOT=/content/drive/MyDrive/EduMathBench_ClassEval
data=/content/drive/MyDrive/EduMathBench_ClassData
bash scripts/local_teammate_run.sh --member 4 --limit 5
bash scripts/local_teammate_run.sh --member 4 --input-file "$data/inputs/shards/shard_01_of_03_inputs.jsonl" --answers-file "$data/answers/class_all_answers.jsonl" --dataset-root "$data" --limit 0 --skip-pull
~~~

检查 `ollama ps` 和 `nvidia-smi`，确认量化模型实际在 GPU 上运行。结束后下载 Drive 里的提交包并断开运行时。

### Kaggle T4×2

1. 创建 Private Notebook，配置 Accelerator 为 **GPU T4 x2**，启用 Internet。将经组长批准可上传的数据包建成 Private Dataset，挂载后在文件面板复制含 `manifest.json` 的目录路径。
2. 把上面的安装单元中 `/content` 改为 `/kaggle/working`。若安装命令需要提权，依 Kaggle 会话权限安装或返回 Colab T4。
3. 把运行单元中的仓库根路径改成 `/kaggle/working/EduMathBench`、输出根改成 `/kaggle/working/EduMathBench_ClassEval`，将 `data` 变量设为步骤 1 复制的路径，成员号及分片按任务卡。先跑 5 题再跑分片。Ollama 按模型大小选择设备，用 `ollama ps` 和 `nvidia-smi` 核对实际放置。
4. 结束前用 **Save Version** 或文件面板下载输出。需要跨会话续跑时，下载并私下保留含 `items/` 的完整对应输出目录，下次恢复同一 `/kaggle/working/EduMathBench_ClassEval/` 路径和数据挂载路径。

## 6. 十项故障速查

| 现象 | 原因 | 修复命令或操作 |
| --- | --- | --- |
| 脚本被 ExecutionPolicy 阻止 | PowerShell 当前进程策略限制脚本 | `Set-ExecutionPolicy -Scope Process Bypass` |
| 11434 端口占用 | Ollama 已启动或其他程序监听端口 | Windows `Get-NetTCPConnection -LocalPort 11434 -State Listen`，Mac/Linux `lsof -nP -iTCP:11434 -sTCP:LISTEN`。若 `ollama list` 正常即可复用，否则退出占用程序再启动 |
| Ollama 未启动 | 应用退出或终端服务未运行 | 新开终端执行 `ollama serve`，原终端执行 `ollama list` |
| C 盘空间不足 | 默认模型缓存位于系统盘 | `New-Item -ItemType Directory -Force D:\ollama_models` 后执行 `[Environment]::SetEnvironmentVariable('OLLAMA_MODELS','D:\ollama_models','User')`，重启应用 |
| 拉取断连 | 下载连接中断 | 重新执行 `ollama pull qwen3.5:0.8b`，按分工换标签，持续失败走第 3 节魔搭 |
| 显存 OOM 或退回 CPU 极慢 | 权重、图像或并发超出显存 | 先 `ollama ps`，再用 `.\scripts\local_teammate_run.ps1 -MemberId 3 -Concurrency 1 -Limit 5 -SkipPull` 冒烟，仍不足导入 Q4 或换云端 |
| 图文探针报错 | 图像组件缺失或标签不支持视觉 | `ollama pull qwen3.5:0.8b` 后执行 `python scripts/local_ollama_preflight.py --model qwen3.5:0.8b --expect-vision` |
| 中断后需要续跑 | 会话终止，部分题尚未完成 | 重新运行第 4 节全量命令，保留原结果目录并检查 `run_summary.json` |
| 中文路径或带空格路径报错 | 参数未整体引用或外部工具路径兼容问题 | `Set-Location -LiteralPath 'D:\EduMathBench'`，再用 `-DatasetRoot 'D:\EduMathBench\class_data'`。Mac/Linux 使用 `cd "$HOME/EduMathBench"`，路径参数加双引号 |
| PR 误传大文件 | 误选工作目录或已提交 items | 本地从提交包解压：`Expand-Archive -LiteralPath (Read-Host '粘贴提交包的完整路径') -DestinationPath .\pr_upload`。网页撤回包含大文件的 PR，从干净的目标分支重建并仅上传 pr_upload 内文件 |

## 7. 人工归因与网页 PR

先开 `score.json` 核对题数、解析率和判分覆盖。从 `spot_check_sample.csv` 的错题开始，按 ID 去 `item_outcomes.jsonl` 和原题复核。抽样不足 40 条错题时，按 ID 从其余错题补齐；错题总数不足 40 时标注全部，实际数量写在 PR。填写 `human_error_category` 和 `human_note`，UTF-8 CSV 保存。运行故障单列记录，待复跑后再做模型错题归因。

| 标签 | 记录口径 |
| --- | --- |
| 识图错误 | 图表、几何标注或选项图读错 |
| 计算错误 | 方法正确，算术或代数运算错误 |
| 概念/公式错误 | 定义、定理、条件或公式使用错误 |
| 格式不合规 | 答案未按题型格式输出或存在冲突 |
| 多选漏选/多选错选 | 多选结果少选、错选或多选 |
| 填空等价表达 | 值或表达式等价但字面判分不同，说明定义域或单位 |
| 疑似原题异常 | 缺图、缺条件或标准答案疑有误，记录证据 |

1. 登录 GitHub，进入 [EduMathBench 仓库](https://github.com/liy222/EduMathBench)。有写入权限在主仓操作，否则 Fork 到个人账号。
2. 从 `main` 新建任务卡指定的分支并切到该分支。进入 `runs/class_eval/`，用 **Add file → Upload files**。在电脑上将提交包解压，将标注后的 CSV 和组员核验文件放入同名运行子目录后拖入上传页面。
3. 提交前核对 `predictions.jsonl`、`run_summary.json`、`run_config.json`、`score.json`、`by_dimension.csv`、`item_outcomes.jsonl`、`spot_check_sample.csv`。检查上传列表，排除 `items/`、权重、数据包、日志和密钥文件。
4. 填写本次模型、分片及量化，提交到指定分支。点击 **Compare & pull request** 或 **Contribute → Open pull request**。
5. 核对目标为 `liy222/EduMathBench:main`，说明设备、模型、量化、预测覆盖、标注数量和失败项。按认领的 Issue 编号填写关联后创建 PR，在 **Files changed** 再核对一次。
