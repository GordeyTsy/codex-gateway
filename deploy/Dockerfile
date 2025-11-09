FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY codex_gateway ./codex_gateway

RUN pip install --no-cache-dir .

ENTRYPOINT ["codex-gateway-server"]
CMD ["--config", "/etc/codex-gateway/gateway.yaml"]
