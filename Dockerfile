FROM python:3.11-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
COPY --from=ghcr.io/amacneil/dbmate:2.36.0 /usr/local/bin/dbmate /usr/local/bin/dbmate
COPY --from=node:24-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:24-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules

RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 libstdc++6 poppler-utils \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

WORKDIR /app

ENV PYTHONBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"



COPY . .

RUN useradd --create-home --uid 10001 appuser
RUN chown -R appuser:appuser /app/

USER appuser


COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project


CMD ["python", "chat_agent.py"]
