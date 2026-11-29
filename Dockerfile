# Switchboard, hosted as a read-only tour (SWITCHBOARD_PUBLIC=1). The console and the live
# agent are in the image too: they stay unloaded until the owner unlocks them with the
# passphrase, so a visitor never reaches a model.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.8.13 /uv /uvx /bin/

WORKDIR /code

# Dependencies first, so a change to the tour does not reinstall the world.
COPY pyproject.toml README.md uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

COPY app ./app
COPY server.py public_mode.py run_models.py ./
COPY static ./static
COPY tour ./tour
COPY recordings ./recordings

# The image holds no secrets. The owner passphrase and the Jev key arrive as Cloud Run
# secrets. The synthetic database and audit log are written at run time, so the app user
# needs those two folders.
RUN useradd --uid 10001 --create-home switchboard \
    && mkdir -p logs app/fixtures \
    && chown -R switchboard logs app/fixtures
USER switchboard

ARG AGENT_VERSION=0.0.0
ENV AGENT_VERSION=${AGENT_VERSION} \
    SWITCHBOARD_PUBLIC=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/code/.venv/bin:${PATH}"

EXPOSE 8080
CMD ["uvicorn", "server:server", "--host", "0.0.0.0", "--port", "8080"]
