# 纯标准库：没有 pip install，没有系统依赖，没有网络。
FROM python:3.12-slim

WORKDIR /app
COPY . /app

# 运行时按平台契约挂载 /input、/app/work、/app/output。
# 默认跑示例案例，把产物写进 /app/output。
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

CMD ["python", "scripts/run_all.py", "--input", "examples/demo-case/input", \
     "--work", "/app/work", "--out", "/app/output", "--built-at", "2026-12-04T00:00:00Z"]

# 自检（不进镜像，构建后手动跑）：
#   docker run --rm arm-intro python scripts/selfcheck.py \
#       --input examples/demo-case/input --work /app/work --out /app/output
#   docker run --rm arm-intro python src/reproduce.py
