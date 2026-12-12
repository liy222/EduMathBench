# 第 @NN@ 组员 · @TITLE@ · 与 @PAIR@ 号互审

指定账号 @LOGIN@，GitHub 用户 ID @UID@。目标仓库 liy222/EduMathBench。个人目录 analysis/member@NN@，分支 member@NN@/analysis。先看「先读我」。下列命令供能使用本机终端的 Agent 参考；文件名中的 NN 已替换。外部操作需在本人明确授权的范围内执行。勿把登录令牌发给任何人。

## 交给本机 Agent 的话

请先读解压目录中的给AI.txt、接口规范.md 和此指南。核对账号及目录，按我已授权的范围连续执行，从环境检查、认领 Issue、方案说明、开发、扩展与测试到暂存审查、推送和 PR。自动填写临时正文、解析真实编号、查询 CI、修复失败、复跑并生成互审草稿，无需我逐步复制命令。只有缺少权限、本人登录、存在冲突、发布范围改变或需要正式审核结论才暂停对应步骤。不要代签审核、合并、强推或改 main。所有链接和测试结果必须来自实际操作。若没有终端，仅输出文件及操作步骤，不声称已经执行。

## A　组员本人先做一次

- 本流程要求 Agent 能读写本机文件、执行 Git 和 gh。本人首次登录，此后交给 Agent 先检查环境。
- 本机准备 Python 3.10+、Git 和 GitHub CLI。本人运行 gh auth login --web，选择本人账号。登录过先查 gh auth status。不要共享组长账号、密钥或验证码。首次登录不等于自动同意公开任何数据。
- 预览包只讨论接口，不创建正式 Issue。组长通知已发布统一入口、正式数据可用后再进行。所有包含真实统计的文件均放在仓库之外。

## B　先查权限与任务，避免重复

~~~sh
git --version
gh --version
gh auth status
gh api user --jq "[.login,.id]"
gh repo view liy222/EduMathBench --json viewerPermission,defaultBranchRef
gh issue list -R liy222/EduMathBench --state all --search "member@NN@ in:title"
gh pr list -R liy222/EduMathBench --state all --head member@NN@/analysis
~~~

执行任何写入前，要求账号为 @LOGIN@、数字 ID 为 @UID@、仓库权限为 WRITE，且本人已接受邀请。若 CLI 当前账号错误或仅有 READ，请本人登录自己的账号或接受仓库邀请。不得借用他人账号。

若组长已分配 Issue，用真实编号认领。若没找到，先确认没有同主题任务，再将任务正文模板复制到仓库外 issue.md，填真实信息。下文以 123 表示实际 Issue 编号、456 表示实际 PR 编号，必须换成查到的编号。文本文件均用 UTF-8，示例假设置于仓库上一级。只执行适用的命令。

~~~sh
gh issue create -R liy222/EduMathBench --title "[member@NN@] @TITLE@" --body-file ../issue.md
gh issue comment 123 -R liy222/EduMathBench --body-file ../approach.md
~~~

approach.md 写本次拟采用的算法选择、接口疑问和准备验证的边界条件。先与搭档核对口径。不要为了留下记录而写空评论。

## C　跟踪组长已建的同仓库分支

只使用 liy222/EduMathBench 的 member@NN@/analysis。不得新建远端分支、改 main、改其他分支、改规则、改标签、改工作流、改 Release 或强推。仅处理自己的任务和获准互审的 PR。组员的本机工作区必须与组长工作区分开。先确认远端分支存在，再按实际情况执行。已有正确的独立克隆则跳过克隆。若工作区有不明改动请停止，禁止重置。

~~~sh
gh api repos/liy222/EduMathBench/branches/member@NN@/analysis --jq .name
gh repo clone liy222/EduMathBench EduMathBench-member@NN@
cd EduMathBench-member@NN@
git remote -v
git status --short
git config user.name
git config user.email
git fetch origin
git switch --track origin/member@NN@/analysis
git branch --show-current
git rev-parse --abbrev-ref "@{upstream}"
~~~

已有本地分支请用 git switch member@NN@/analysis，干净且仅落后时可 git merge --ff-only origin/member@NN@/analysis。核对当前分支、上游分别为 member@NN@/analysis 和 origin/member@NN@/analysis。若缺少 run_analysis.py，请先通知组长同步公共基线。不能从 main 自行重建分支。Git 作者邮箱必须是本人已绑定 GitHub 的邮箱或本人 noreply 邮箱，不替他人配置身份。

提交及推送前各核对 git remote get-url --push --all origin 只有一个地址且准确指向 github.com/liy222/EduMathBench。检查暂存区和 git diff --name-only origin/main...HEAD，仅限本人的六个文件。推送拒绝或远端已有新提交时先核查差异，不自动覆盖。普通推送必须显式指定下文的目标分支。

## D　编程、测试与改进

在仓库外解压正式包，按「给AI.txt」生成程序，先审查代码。运行检查后，Agent 根据数据选择一项合理的扩展并补一个有预期值的测试，记录理由、前后差异和两处独立复算（标明实际执行者）。最终将下列六份文件复制到仓库 analysis/member@NN@/。示例输出用自编公开数据产生。私有 result.csv 不提交。首次成功后在仓库根目录运行：

~~~sh
python analysis/member@NN@/analyze.py analysis/member@NN@/example.csv analysis/member@NN@/example_result.csv
python run_analysis.py --member @N@
git status --short
git add -- analysis/member@NN@/analyze.py analysis/member@NN@/test_analyze.py analysis/member@NN@/example.csv analysis/member@NN@/example_result.csv analysis/member@NN@/check.json analysis/member@NN@/report.md
git diff --cached --stat
git diff --cached --check
git diff --cached
~~~

核对暂存区只有本人的预期改动，无个人资料、绝对路径、真实表、原题、凭据、聊天记录。若原来已有其他文件暂存，先停下处理。按实际进展提交，勿凑次数。修改代码后要同步更新解压目录、重跑检查、复制最新 check.json 和示例输出。

~~~sh
git commit -m "feat(member@NN@): 实现@TITLE@与可复现样例"
git remote get-url --push origin
git diff --name-only origin/main...HEAD
git branch --show-current
git push origin HEAD:refs/heads/member@NN@/analysis
~~~

## E　创建或更新同一条 PR

将 PR 模板填入仓库外 ../pr.md，正文含 Closes #实际编号。创建前核对 head 是已分配的同仓库分支。已有 PR 时直接向原分支推送，不重复创建。

~~~sh
gh pr create -R liy222/EduMathBench --base main --head member@NN@/analysis --title "[member@NN@] @TITLE@" --body-file ../pr.md
gh pr checks 456 -R liy222/EduMathBench --watch
gh pr view 456 -R liy222/EduMathBench --json url,headRefOid,state
~~~

CI 未触发、网络中断均不能写成通过。失败时查看 Actions 日志，定位、补测试、修复、重跑后向原分支提交。禁止通过跳过检查解决失败。

## F　核对 @PAIR@ 号模块

在单独目录查看搭档 PR，不直接运行未经审查的代码。下例 789 是搭档 PR，替换为对方的真实编号。确认来源、代码和修改内容后才 checkout。使用无密钥的独立环境，先跑公开示例。再把已审核源码复制到搭档正式包的独立副本，在本地复跑，保留原 check.json 作比较。

~~~sh
gh pr diff 789 -R liy222/EduMathBench
gh pr checkout 789 -R liy222/EduMathBench --detach
python run_analysis.py --member @P@
~~~

由 Agent 用独立方法另测一个边界，核对结果摘要。将实际审核意见放在 ../review.md。若本人已授权发表普通技术评论，可使用以下命令并标注由 Agent 代跑、待本人确认。正式批准、要求修改和合并由相应人员作出判断。无法使用 Review 时可改用 gh pr comment。

~~~sh
gh pr review 789 -R liy222/EduMathBench --comment --body-file ../review.md
~~~

核对原作者修订后的提交。保留提交 SHA 和审查记录，不压缩历史、不自行合并或删除分支。组长通过 Create a merge commit 合并。将真实 Issue、PR、检查和互审链接交给组长。禁止捏造问题、复查或提交历史。

## Agent 自动生成以下正文并替换所有占位符

**Issue**　我的研究问题、输入字段和范围、输出怎样被统一报告使用、个人扩展选择、边界测试及预期、验收人。

**PR**　Closes #实际编号。算法和接口、实际运行命令与结果、示例输入输出、两处复算结论、辅助工具使用范围、需要搭档检查的具体问题。

**互审**　被审提交 SHA、环境、复跑命令、测试数、指纹是否相同、独立样例及预期和实测、建议或未覆盖范围。无需贴真实私有数据。
