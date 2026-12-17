# 异环每日 Flow

[默认流程](nte-daily.json) 的 `steps` 按数组顺序执行。可调整顺序、用 `"enabled": false` 停用某一项，或复制一份 JSON 编排其他组合。`on_error` 可设为 `continue` 或 `stop`，对失败和结果未确认生效。`finally` 按顺序执行收尾任务，包括前面的任务失败停止或收到 Ctrl+C 时。默认只有启动失败会停止后续日常。

从 Windows 项目根目录查看任务和计划。

```powershell
python -B scripts/run_flow.py --list-tasks
python -B scripts/run_flow.py --plan
```

在本机分身的管理员终端中运行默认流程，或以 `--task` 单独运行一个任务单元。

```powershell
python -B scripts/run_flow.py
python -B scripts/run_flow.py --task nte.elyms_gift
python -B scripts/run_flow.py --task nte.close
```

在进程级执行时使用项目 `.tools/OK-NTE` 内的便携版。Flow 会自动部署所需任务卡。关闭已运行的同一套 OK-NTE 后再运行 Flow。单独执行日常任务前需在分身里启动游戏，可先运行 `--task nte.start`。关闭游戏只匹配当前分身中的游戏进程。

每次运行在 `.tools/flow-runs` 下保存 `flow.json` 和各 OK-NTE 单元的日志。结果状态包括完成、跳过、失败、未确认和取消。环期赏令和棉棉家具目前只有操作结果，尚无独立的到账核验。曳尔沐礼物沿用原任务设置，默认等待 120 秒。

## 蓝色星原每日 Flow

[蓝色星原流程](ap-daily.json) 按顺序启动游戏、刷体力、购买种子、领取家园产出、处理家园订单和相关生产、领取每日奖励、循环磨坊生产。磨坊任务结束后，收尾任务关闭本次流程使用的分身游戏进程。

```powershell
python -B scripts/run_flow.py --flow flows/ap-daily.json --plan
python -B scripts/run_flow.py --flow flows/ap-daily.json
python -B scripts/run_flow.py --task ap.orders
```

在本机分身的管理员终端执行。默认使用 `D:\AzurPromilia\AzurPromilia_Game\AzurPromilia.exe`，也可用 `--ap-exe <路径>` 指定已安装的客户端。各任务沿用 `.tools/OK-AP` 的配置。磨坊循环领取成品并排产，直到队列清空且没有启用的配方能继续生产。循环任务没有固定的单项时限。家园订单等待上限为 10 分钟，超时会写入日志，流程继续领奖、安排磨坊生产和收尾。

每日奖励沿用 OK-AP 的「每日收菜」，包括领取邮件附件、商城每日惊喜盒子、日常和周常活跃度奖励、大月卡任务及奖励。已读邮件的清理沿用 OK-AP 的任务配置。

日志和汇总保存在 `.tools/flow-runs`。原生任务正常返回时记录完成，单项日志保留游戏操作明细。
