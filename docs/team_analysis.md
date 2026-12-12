# 全班文字评测的开发与合并

使用 Python 3.10 或更新版。公开测试只使用虚构样例。课程数据、逐题结果、开发者身份映射和任务包由组长在仓库外单独管理。

## 模块分工

|分支|研究问题|搭档|
|---|---|---|
|member01/analysis|排名与配对显著性|06|
|member02/analysis|学科分层与学段偏差|03|
|member03/analysis|多选错误与选项级 F1|02|
|member04/analysis|填空规范化和覆盖率|05|
|member05/analysis|规模回退和效率|04|
|member06/analysis|独立评分审计|01|

## 开发和检查

1. 用本人账号领取对应 Issue，说明方法、分母和边界样例。跟踪原仓库已分配的分支，只改动 `analysis/memberNN/`。在实际工作中记录使用的辅助工具、实测与未验证内容。
2. 提交 `analyze.py`、`test_analyze.py`、`example.csv`、`example_result.csv`、`check.json` 和 `report.md`。自编公开样例，按 [接口规范](../scripts/team_api.py) 输出。不要提交真实输入。测试至少包含正常、边界、异常及扩展在内的五个有效用例。
3. 例如 01 号在仓库根目录执行 `python run_analysis.py --member 1`。在 PR 中关联实际 Issue、测试和需要复查的内容。搭档先看代码，再在隔离环境复跑，记录所查提交 SHA 和一条独立边界复算。修正后重新检查。
4. 公共检查命令如下。没有成员模块时只检查框架，不代表六个模块已验收。

```sh
python -m unittest discover -s tests -p test_team_api.py
python -m unittest discover -s tests -p test_course_round.py
python run_analysis.py --available
```

## 组长合并

核对最新提交、文件范围、复核意见与 CI。六项均交付后在隔离环境执行 `python run_analysis.py --all`，再用 `--all --inputs` 加私有批次输入目录验证真实汇总。审核通过后逐个选择 **Create a merge commit**，保留原始提交和分支。不得用压缩合并、变基或强推重写协作历史。

合并后刷新远端引用，用 `git merge-base --is-ancestor 已审提交SHA origin/main` 核对退出码为 0。记录 Issue、PR、审核、测试摘要及合并提交链接，保留原始检查证据。GitHub 上的讨论需要通过对应链接查看。
