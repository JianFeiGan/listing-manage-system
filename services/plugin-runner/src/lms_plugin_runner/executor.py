"""插件子进程执行器：按 handler 字符串在独立子进程内执行并控制超时。"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ExecutionOutcome:
    """单次插件执行结果（status: ok / timeout / error）。"""

    status: str
    output: Any = None
    error: str | None = None
    duration_ms: int = 0


def load_handler(handler: str) -> Any:
    """解析 <module>:<func> 形式的 handler 字符串并导入可调用对象。"""
    if ":" not in handler:
        raise ValueError(f"handler 格式必须为 <module>:<func>：{handler!r}")
    module_name, func_name = handler.split(":", 1)
    if not module_name or not func_name:
        raise ValueError(f"handler 格式非法：{handler!r}")
    module = importlib.import_module(module_name)
    func = getattr(module, func_name)
    if not callable(func):
        raise TypeError(f"handler 不可调用：{handler!r}")
    return func


def _child_main() -> None:
    """子进程入口：从 stdin 读取 JSON，执行 handler，把结果写回 stdout。"""
    request = json.loads(sys.stdin.read())
    handler = load_handler(request["handler"])
    output = handler(request.get("payload"))
    sys.stdout.write(json.dumps({"ok": True, "output": output}))
    sys.stdout.flush()


async def execute_handler(
    handler: str,
    payload: dict[str, Any] | Any,
    *,
    timeout_ms: int = 1000,
) -> ExecutionOutcome:
    """在独立子进程中执行 handler，超时强制 kill，异常转为 status='error'。"""
    started = time.perf_counter()

    def _elapsed_ms() -> int:
        return max(0, int((time.perf_counter() - started) * 1000))

    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "from lms_plugin_runner.executor import _child_main; _child_main()",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except Exception as exc:
        return ExecutionOutcome(
            status="error", error=f"{type(exc).__name__}: {exc}", duration_ms=_elapsed_ms()
        )

    body = json.dumps({"handler": handler, "payload": payload}).encode("utf-8")
    timeout_seconds = max(timeout_ms, 1) / 1000.0
    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(body), timeout=timeout_seconds
        )
    except TimeoutError:
        proc.kill()
        await proc.communicate()
        return ExecutionOutcome(
            status="timeout",
            error=f"执行超过 timeout_ms={timeout_ms} 已强制终止",
            duration_ms=_elapsed_ms(),
        )
    except Exception as exc:
        if proc.returncode is None:
            proc.kill()
            await proc.communicate()
        return ExecutionOutcome(
            status="error", error=f"{type(exc).__name__}: {exc}", duration_ms=_elapsed_ms()
        )

    duration_ms = _elapsed_ms()
    if proc.returncode != 0:
        err = stderr.decode("utf-8", errors="replace").strip()
        return ExecutionOutcome(
            status="error",
            error=err[-2000:] or f"子进程退出码 {proc.returncode}",
            duration_ms=duration_ms,
        )
    try:
        parsed = json.loads(stdout.decode("utf-8"))
        return ExecutionOutcome(
            status="ok", output=parsed.get("output"), duration_ms=duration_ms
        )
    except Exception as exc:
        return ExecutionOutcome(
            status="error",
            error=f"子进程输出解析失败：{type(exc).__name__}: {exc}",
            duration_ms=duration_ms,
        )


if __name__ == "__main__":
    _child_main()
