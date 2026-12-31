"""插件子进程执行器：按 handler 字符串在独立子进程内执行并控制超时。"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import signal
import sys
import time
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from lms_plugin_sdk.types import MAX_TIMEOUT_MS
from lms_shared.logging import get_logger

logger = get_logger(__name__)

DEFAULT_ALLOWED_MODULE = "lms_plugin_runner"
_ALLOWED_MODULES_ENV = "PLUGIN_ALLOWED_MODULES"
# 子进程只继承最小环境变量白名单，不泄露数据库/密钥等敏感配置
_SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "PYTHONIOENCODING", "HOME")


@dataclass(frozen=True)
class ExecutionOutcome:
    """单次插件执行结果（status: ok / timeout / error）。"""

    status: str
    output: Any = None
    error: str | None = None
    duration_ms: int = 0


def allowed_module_prefixes() -> tuple[str, ...]:
    """读取 handler 允许的模块前缀（env PLUGIN_ALLOWED_MODULES，逗号分隔）。"""
    raw = os.environ.get(_ALLOWED_MODULES_ENV, DEFAULT_ALLOWED_MODULE)
    prefixes = tuple(item.strip() for item in raw.split(",") if item.strip())
    return prefixes or (DEFAULT_ALLOWED_MODULE,)


def _is_module_allowed(module_name: str) -> bool:
    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in allowed_module_prefixes()
    )


def validate_handler(handler: str) -> None:
    """校验 handler 格式与模块 allowlist；不合法抛 ValueError。"""
    if ":" not in handler:
        raise ValueError(f"handler 格式必须为 <module>:<func>：{handler!r}")
    module_name, func_name = handler.split(":", 1)
    if not module_name or not func_name:
        raise ValueError(f"handler 格式非法：{handler!r}")
    if not _is_module_allowed(module_name):
        raise ValueError(f"handler 模块不在 allowlist 中：{module_name}")


def load_handler(handler: str) -> Any:
    """校验 allowlist 后解析 <module>:<func> 并导入可调用对象。"""
    validate_handler(handler)
    module_name, func_name = handler.split(":", 1)
    module = importlib.import_module(module_name)
    func = getattr(module, func_name)
    if not callable(func):
        raise TypeError(f"handler 不可调用：{handler!r}")
    return func


def _child_env() -> dict[str, str]:
    """构造子进程的最小环境变量（白名单 + allowlist，不含敏感配置）。"""
    env: dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        value = os.environ.get(key)
        if value is not None:
            env[key] = value
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env[_ALLOWED_MODULES_ENV] = ",".join(allowed_module_prefixes())
    return env


def _child_main() -> None:
    """子进程入口：从 stdin 读取 JSON，执行 handler，把结果写回 stdout。"""
    request = json.loads(sys.stdin.read())
    handler = load_handler(request["handler"])
    output = handler(request.get("payload"))
    sys.stdout.write(json.dumps({"ok": True, "output": output}))
    sys.stdout.flush()


async def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    """杀掉子进程所在进程组，并对回收等待设上限。"""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        with suppress(ProcessLookupError):
            proc.kill()
    try:
        await asyncio.wait_for(proc.communicate(), timeout=5)
    except TimeoutError:
        pass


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

    effective_ms = min(max(timeout_ms, 1), MAX_TIMEOUT_MS)
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "from lms_plugin_runner.executor import _child_main; _child_main()",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_child_env(),
            start_new_session=True,
        )
    except Exception:
        logger.exception("插件子进程启动失败 handler=%s", handler)
        return ExecutionOutcome(status="error", error="handler 启动失败", duration_ms=_elapsed_ms())

    body = json.dumps({"handler": handler, "payload": payload}).encode("utf-8")
    timeout_seconds = effective_ms / 1000.0
    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(body), timeout=timeout_seconds
        )
    except TimeoutError:
        await _kill_process_tree(proc)
        return ExecutionOutcome(
            status="timeout",
            error=f"执行超过 timeout_ms={effective_ms} 已强制终止",
            duration_ms=_elapsed_ms(),
        )
    except Exception:
        if proc.returncode is None:
            await _kill_process_tree(proc)
        logger.exception("插件子进程通信失败 handler=%s", handler)
        return ExecutionOutcome(status="error", error="handler 执行异常", duration_ms=_elapsed_ms())

    duration_ms = _elapsed_ms()
    if proc.returncode != 0:
        stderr_text = stderr.decode("utf-8", errors="replace").strip()
        logger.error(
            "插件 handler 执行失败 handler=%s exit_code=%s duration_ms=%s stderr=%s",
            handler,
            proc.returncode,
            duration_ms,
            stderr_text[-2000:],
        )
        return ExecutionOutcome(
            status="error",
            error=f"handler 执行失败（退出码 {proc.returncode}）",
            duration_ms=duration_ms,
        )
    try:
        parsed = json.loads(stdout.decode("utf-8"))
        return ExecutionOutcome(
            status="ok", output=parsed.get("output"), duration_ms=duration_ms
        )
    except Exception:
        logger.error("插件 handler 输出解析失败 handler=%s", handler)
        return ExecutionOutcome(
            status="error",
            error="handler 输出解析失败",
            duration_ms=duration_ms,
        )


if __name__ == "__main__":
    _child_main()
