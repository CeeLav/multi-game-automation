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

## 白银之城每日 Flow

[白银之城流程](sp-daily.json) 基于 OK-SPA（[yiboTvT/ok-spa](https://github.com/yiboTvT/ok-spa)）执行：先恢复/快速启动游戏并处理登录画面，再运行一键日常（含城市地产与免费奖励）、咖啡工坊、红藤卡牌，最后关闭游戏。默认会实际领取奖励；如只想预览，请在平台节点配置中把 `Read Only (No Claim)` 改回 `true`。

可在网页控制台「工具」页一键下载/升级 OK-SPA（源码模式，依赖安装在 `.tools/OK-SPA/venv`），然后在「编排」页运行该 Flow。需要 Windows x64、Python 3.12、简体中文 16:9 客户端；建议在分身的管理员终端执行。游戏路径可在「工具」页的「白银之城游戏路径」填写 Shipping.exe 或游戏根目录，留空时由 OK-SPA 自动查找。

任务目录会随 OK-SPA 升级自动扫描其一次性任务；上游的常驻触发任务（自动登录、自动战斗、化解、闪避、跳过剧情、收集线索等）暂不暴露为独立 Flow 节点。`sp.start` 节点已负责恢复/快速启动游戏并点击登录画面。

命令行方式：

```powershell
python -B scripts/run_flow.py --flow flows/sp-daily.json --plan
python -B scripts/run_flow.py --flow flows/sp-daily.json
python -B scripts/run_flow.py --task sp.coffee
```

`--sp-exe <路径>` 可指定白银之城客户端。快速启动由 OK-SPA 自带的启动握手助手完成，其进程会在游戏运行期间保持；任务节点结束后游戏不会自动关闭，除非执行收尾的 `sp.close`。

## 白银之城·红藤卡牌专用 Flow

[红藤卡牌流程](sp-cardgame.json) 的步骤为：`sp.start` 启动并登录游戏、自动从主界面进入红藤秘弈，`AutoCardGameTask` 运行红藤卡牌推关，`sp.close` 关闭游戏。它不执行日常、咖啡工坊等其它任务。`sp.start` 节点通过 `Enter Redvine` 配置自动完成「城中动向 → 万能事务 → 红藤秘弈 → 快速移动 → 与牌桌交互」，无需先手动打开红藤玩法。默认不领取奖励（`Claim Rewards=false`）；如需领奖，请在「编排」页打开该节点的配置并勾选 `Claim Rewards`，每次领奖会消耗 5 行程。

红藤任务会优先接续未完成的对局：关卡选择页出现「继续游戏」时会继续当前进度，不会点「结算」重置；需要新开局时会自动选择已解锁的最高难度（难度 I–VIII 中最高的一项）。`sp.start` 如果发现游戏已经停在红藤界面（对战、结算或关卡选择），会把当前界面直接交给 `AutoCardGameTask` 处理，不会重复进入。

```powershell
python -B scripts/run_flow.py --flow flows/sp-cardgame.json --plan
python -B scripts/run_flow.py --flow flows/sp-cardgame.json
```
