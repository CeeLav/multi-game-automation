"""Run independent game task units in the order described by a Flow JSON file."""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from ap_flow_adapter import AP_TASKS, DEFAULT_GAME, ApExecutor
from nte_flow_adapter import TASKS as NTE_TASKS, NteExecutor, install_task_cards, run_lock
from sp_flow_adapter import SP_TASKS, SpaExecutor


TASKS = {**NTE_TASKS, **AP_TASKS, **SP_TASKS}


DEFAULT_FLOW = Path(__file__).resolve().parents[1] / "flows" / "nte-daily.json"
INCOMPLETE = {"failed", "unconfirmed", "cancelled"}


@dataclass(frozen=True)
class Step:
    task: str
    enabled: bool = True
    on_error: str = "continue"


def load_flow(path):
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(document, dict)
        or set(document) - {"schema_version", "name", "description", "steps", "finally"}
        or not isinstance(document.get("name"), str)
        or not document["name"].strip()
    ):
        raise ValueError("Flow 需要有效的 name、steps，可选 finally。")

    def read_steps(items, section):
        if not isinstance(items, list):
            raise ValueError(f"{section} 必须是任务列表。")
        steps = []
        for index, item in enumerate(items, 1):
            label = f"{section}[{index}]"
            if not isinstance(item, dict) or set(item) - {"task", "enabled", "on_error"}:
                raise ValueError(f"{label} 含有未知字段或格式错误。")
            task = item.get("task")
            if not isinstance(task, str) or task not in TASKS:
                raise ValueError(f"{label} 的任务不存在：{task!r}。")
            enabled = item.get("enabled", True)
            on_error = item.get("on_error", "continue")
            if type(enabled) is not bool or on_error not in ("continue", "stop"):
                raise ValueError(f"{label} 的 enabled 或 on_error 无效。")
            if section == "finally" and on_error == "stop":
                raise ValueError(f"{label} 的收尾任务须允许后续收尾继续。")
            steps.append(Step(task, enabled, on_error))
        return steps

    steps = read_steps(document.get("steps"), "steps")
    cleanup = read_steps(document.get("finally", []), "finally")
    if not steps and not cleanup:
        raise ValueError("Flow 需要至少一个任务单元。")
    return document["name"], steps, cleanup


def execute_flow(steps, cleanup, execute, report):
    outcome = []
    halted = False

    def execute_step(step, phase, blocked=False):
        if not step.enabled:
            status, detail = "skipped", "任务在 Flow 中已禁用。"
        elif blocked:
            status, detail = "skipped", "Flow 已停止。"
        else:
            try:
                status, detail = execute(step.task)
            except KeyboardInterrupt:
                status, detail = "cancelled", "已请求停止。"
            except Exception as error:
                status, detail = "failed", str(error) or type(error).__name__
        outcome.append({"task": step.task, "phase": phase, "status": status, "detail": detail})
        report(outcome)
        return status

    try:
        for step in steps:
            status = execute_step(step, "steps", halted)
            if status == "cancelled" or (status in INCOMPLETE and step.on_error == "stop"):
                halted = True
    finally:
        for step in cleanup:
            execute_step(step, "finally")
    return outcome


def as_json(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--flow", type=Path, help="按指定 JSON 运行 Flow，默认运行异环每日流程")
    mode.add_argument("--task", choices=TASKS, help="只运行指定任务单元")
    mode.add_argument("--list-tasks", action="store_true", help="列出已注册的任务单元")
    mode.add_argument("--install", action="store_true", help="将任务卡部署到项目自带的 OK-NTE")
    parser.add_argument("--plan", action="store_true", help="显示计划")
    parser.add_argument("--ap-exe", type=Path, default=DEFAULT_GAME, help="指定蓝色星原客户端路径")
    parser.add_argument("--sp-exe", type=Path, default=None, help="指定白银之城 Shipping.exe 或游戏根目录")
    args = parser.parse_args()

    if args.list_tasks:
        print(as_json({task: spec.title for task, spec in TASKS.items()}))
        return 0
    if args.install:
        if args.plan:
            parser.error("--install 不能与 --plan 同用")
        with run_lock():
            install_task_cards()
        print("已部署异环任务卡。")
        return 0

    if args.task:
        name, steps, cleanup = TASKS[args.task].title, [Step(args.task)], []
    else:
        name, steps, cleanup = load_flow(args.flow or DEFAULT_FLOW)
    if args.plan:
        print(as_json({
            "name": name, "steps": [vars(step) for step in steps],
            "finally": [vars(step) for step in cleanup],
        }))
        return 0

    enabled = {step.task for step in steps + cleanup if step.enabled}
    nte_tasks = enabled.intersection(NTE_TASKS)
    ap_tasks = enabled.intersection(AP_TASKS)
    sp_tasks = enabled.intersection(SP_TASKS)
    with run_lock():
        nte = (
            NteExecutor(any(NTE_TASKS[task].card for task in nte_tasks))
            if nte_tasks or not (ap_tasks or sp_tasks)
            else None
        )
        base_dir = nte.directory if nte else None
        ap = (
            ApExecutor(args.ap_exe, base_dir, close_existing=ap_tasks == {"ap.close"})
            if ap_tasks
            else None
        )
        base_dir = ap.directory if ap else base_dir
        sp = (
            SpaExecutor(args.sp_exe, base_dir, close_existing=sp_tasks == {"sp.close"})
            if sp_tasks
            else None
        )
        summary = (nte or ap or sp).directory / "flow.json"

        def dispatch(task):
            if task in SP_TASKS:
                return sp.run(task)
            executor = ap if task in AP_TASKS else nte
            return executor.run(task)

        def report(outcome):
            result = outcome[-1]
            print(f"{TASKS[result['task']].title} [{result['status']}] {result['detail']}",
                  file=sys.stderr, flush=True)
            temporary = summary.with_suffix(".tmp")
            temporary.write_text(as_json({"name": name, "steps": outcome}), encoding="utf-8")
            temporary.replace(summary)

        outcome = execute_flow(steps, cleanup, dispatch, report)
    print(as_json({"name": name, "log": str(summary), "steps": outcome}))
    if any(record["status"] == "cancelled" for record in outcome):
        return 130
    return int(any(record["status"] in INCOMPLETE for record in outcome))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError, OSError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
