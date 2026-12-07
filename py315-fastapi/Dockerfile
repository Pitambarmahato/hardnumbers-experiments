FROM ghcr.io/astral-sh/uv:debian-slim
ARG PY
ENV UV_PYTHON_PREFERENCE=only-managed
COPY requirements.txt .
RUN uv python install $PY && uv venv -p $PY /venv && uv pip install -p /venv -r requirements.txt
ENV PATH=/venv/bin:$PATH
WORKDIR /app
COPY app.py .
CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port 3000 --workers $WORKERS --loop uvloop --http httptools --no-access-log --log-level warning"]
