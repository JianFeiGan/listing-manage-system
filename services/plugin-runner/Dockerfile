# plugin-runner 服务镜像（构建上下文为仓库根目录）
FROM python:3.15-slim

COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

WORKDIR /app

# 仅复制工作区构建所需文件（不含 .venv、.git、测试与本地环境配置）
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY services ./services

# --all-packages 确保 uv workspace 内所有成员包及其依赖安装进虚拟环境
RUN uv sync --frozen --no-dev --all-packages

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

CMD ["uvicorn", "lms_plugin_runner.main:app", "--host", "0.0.0.0", "--port", "8000"]
