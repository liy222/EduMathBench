# 组员 4 任务卡 分片与Qwen2.5-VL-7B

## ① 你的任务与目标产物

负责 Qwen2.5-VL-7B 的第 1 分片和全班数据初检。经组长分配可在同一分片协跑 4B。提交轻量结果文件、人工标注后的抽检表及你的核验记录，分支 `eval/m4-qwen25-vl-7b`。正式输入为 `class_data/inputs/shards/shard_01_of_03_inputs.jsonl`，分片命名按 3 份示例；若组长改发分片，从发放清单复制具体相对路径，并在命令和 PR 中同步。离线判分使用 `class_data/answers/class_all_answers.jsonl`。

## ② 硬件与网络自检

优先使用云端 T4，本地备选 8 GB 独显。先留出至少 5 GB 可用空间，下载前按实际模型文件大小留出更多空间。连接电源，关闭接电时自动休眠，笔记本保持开盖。确认可访问 GitHub 和计划使用的模型站点。预估 6–30 秒/题，5 题冒烟后按平均耗时和题数重估全量耗时。

在 [EduMathBench](https://github.com/liy222/EduMathBench) 点 **Code → Download ZIP**，解压并进入仓库根目录。把组长给的数据包完整解压为 `class_data/`，保留 `assets/` 相对路径。Windows 安装 Python 3.12 时加到 PATH，再安装并打开 [Ollama Windows](https://ollama.com/download/windows)。Mac 安装 Python 3.12 和 [Ollama macOS](https://ollama.com/download/mac)，首次打开应用时安装命令行工具。Linux 安装对应发行版的 Python 与 Ollama。

Windows PowerShell

~~~powershell
Set-ExecutionPolicy -Scope Process Bypass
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

若 `ollama list` 提示连接失败，在另一终端运行 `ollama serve`。Windows 磁盘空间紧张时先退出 Ollama，再执行 `New-Item -ItemType Directory -Force D:\ollama_models` 和 `[Environment]::SetEnvironmentVariable('OLLAMA_MODELS','D:\ollama_models','User')`，从开始菜单重新打开 Ollama。

## ③ 准备与拉取模型（含国内镜像）

保持 Ollama 运行，在另一个终端执行

~~~text
ollama pull qwen2.5vl:7b
ollama show qwen2.5vl:7b
ollama list
~~~

显存允许时优先 Q8_0，显存不足时用 Q4_K_M。选择视觉模型时从官方标签开始，并通过图文预检。 官方下载慢时，在 [魔搭](https://modelscope.cn/models) 搜索 `qwen2.5-vl-7b` 与 `GGUF`。核对许可证、模型版本与量化，进入文件页复制 GGUF 文件名。选择 ASCII 文件名并避免空格。下面示例用 `edumathbench-gguf` 保存导入模型，视觉任务还需核对同版本图像组件，图文探针失败则回官方视觉标签。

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

用导入版本时给第 ④ 节的 Windows 两条运行命令都加 `-ModelOverride edumathbench-gguf -UseModelScope`，macOS/Linux 两条命令都加 `--model edumathbench-gguf --use-modelscope`。保留跳过拉取参数，并记录源仓库及量化。

## ④ 5 题冒烟测试与全量运行命令（直接可复制）

先执行各平台第一条命令，检查探针、预测 5 行及对应 ID。确认结果后执行第二条命令。正式运行中断后重跑第二条命令，原数据路径、模型标签、量化及 `items/` 检查点均用于定位续跑。同一输出目录只运行一个进程。

Windows PowerShell

~~~powershell
.\scripts\local_teammate_run.ps1 -MemberId 4 -Limit 5 -SkipPull
.\scripts\local_teammate_run.ps1 -MemberId 4 -InputFile class_data/inputs/shards/shard_01_of_03_inputs.jsonl -AnswersFile class_data/answers/class_all_answers.jsonl -DatasetRoot class_data -Limit 0 -SkipPull
~~~

macOS / Linux

~~~bash
bash scripts/local_teammate_run.sh --member 4 --limit 5 --skip-pull
bash scripts/local_teammate_run.sh --member 4 --input-file class_data/inputs/shards/shard_01_of_03_inputs.jsonl --answers-file class_data/answers/class_all_answers.jsonl --dataset-root class_data --limit 0 --skip-pull
~~~

选免费 Colab T4 时用量化 Ollama。新建 Notebook 并选 T4，运行 `from google.colab import drive; drive.mount("/content/drive")`，将适配包放入 `MyDrive/EduMathBench_ClassData/`。在新单元粘贴安装和服务检查代码。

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

再建一个单元，先看 5 题结果，再把正式分片命令单独运行。

~~~bash
%%bash
set -euo pipefail
cd /content/EduMathBench
export EDUMATHBENCH_OUT_ROOT=/content/drive/MyDrive/EduMathBench_ClassEval
data=/content/drive/MyDrive/EduMathBench_ClassData
bash scripts/local_teammate_run.sh --member 4 --limit 5
bash scripts/local_teammate_run.sh --member 4 --input-file "$data/inputs/shards/shard_01_of_03_inputs.jsonl" --answers-file "$data/answers/class_all_answers.jsonl" --dataset-root "$data" --limit 0 --skip-pull
~~~

Kaggle 备选步骤为创建 Private Notebook，选 GPU T4×2，启用 Internet 并挂载经组长批准的 Private Dataset。去掉挂载 Drive 的单元，把上面两段代码的 `/content` 工作路径改为 `/kaggle/working`，另把 `data` 改成文件面板中含 `manifest.json` 的挂载路径，输出根设为 `/kaggle/working/EduMathBench_ClassEval`。结束前 Save Version 或下载输出，需续跑时私下备份并恢复原输出目录及数据挂载路径。用 `ollama ps` 看实际 GPU 放置。若组长安排 4B 协跑，给两条运行命令都加 `--model qwen3.5:4b`，复核并记录实际模型。

## ⑤ 错题抽检与 40 题标注要求

核对 `score.json` 的匹配覆盖，检查 `run_summary.json` 中的超时、解析失败与跳过。根据 `spot_check_sample.csv` 的 ID 对照题干、模型回答和标准答案。优先标注错题。样本中错题不足 40 条，从 `item_outcomes.jsonl` 中按 ID 补充未标注错题；总数不足 40 条时保留真实数量并在 PR 说明。保存 UTF-8 CSV，填写 `human_error_category` 与 `human_note`，每题用一句话写依据。传输失败与测试环境问题写入运行说明。

| 标签 | 记录口径 |
| --- | --- |
| 识图错误 | 图表、几何标注或选项图读错 |
| 计算错误 | 方法正确，算术或代数运算错误 |
| 概念/公式错误 | 定义、定理、条件或公式使用错误 |
| 格式不合规 | 答案未按题型格式输出或存在冲突 |
| 多选漏选/多选错选 | 多选结果少选、错选或多选 |
| 填空等价表达 | 值或表达式等价但字面判分不同，说明定义域或单位 |
| 疑似原题异常 | 缺图、缺条件或标准答案疑有误，记录证据 |

另交 `m4_dataset_audit.md`，从 `manifest.json` 和 `reports/dataset_audit.md` 核对全班总题数、分片题数之和、图片路径、重复 ID、隔离条目和来源分组覆盖。抽查分片首尾 ID、对应答案及至少 5 张图片，逐条记 ID 和结果。

## ⑥ GitHub 网页 5 步提交 PR 与自查勾选

1. 登录 [EduMathBench](https://github.com/liy222/EduMathBench)。有写入权限则在主仓操作，否则点 **Fork**。
2. 从 `main` 创建并切换到分支 `eval/m4-qwen25-vl-7b`，进入 `runs/class_eval/` 选择 **Add file → Upload files**。
3. 解压运行脚本打印的 `*_pr_bundle.zip`。将标注后的 CSV 覆盖解压目录内的原抽检表，再把该目录及核验记录拖入上传框。核对七个结果文件名后提交到该分支。
4. 点击 **Compare & pull request** 或 **Contribute → Open pull request**，核对目标 `liy222/EduMathBench:main`。
5. 填写设备、实际标签、量化、分片、预测条数、标注题数和失败项，关联认领的 Issue。创建后打开 **Files changed** 复查。

- [ ] 分支为 `eval/m4-qwen25-vl-7b`。
- [ ] 包含 `predictions.jsonl`、`run_summary.json`、`run_config.json`、`score.json`、`by_dimension.csv`、`item_outcomes.jsonl`、`spot_check_sample.csv`。
- [ ] 抽检标签及备注已保存，标注数量和覆盖已记录。
- [ ] 上传列表已排除 `items/`、模型权重、原始数据包、日志及密钥。
