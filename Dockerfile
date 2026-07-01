FROM python:3.12-slim

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
COPY pyproject.toml README.md ./
COPY src ./src

RUN uv sync --no-dev --frozen --no-install-project || uv sync --no-dev --no-install-project
RUN uv pip install --system .

EXPOSE 8001

CMD ["uvicorn", "electiondata_chatbot_api.main:app", "--host", "0.0.0.0", "--port", "8001"]
