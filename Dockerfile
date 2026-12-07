# Ch 15: Desk API image. Built in the cloud by `az containerapp up --source .` (no local Docker needed).
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY desk/ desk/
# CPU-only torch first: the default wheel bundles CUDA (~2 GB more) that a Container App cannot use
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \n && pip install --no-cache-dir . uvicorn
COPY data/ data/
COPY skills/ skills/
COPY AGENTS.md permissions.json mcp_servers.json ./
# Build the vector index and download the local embedding/rerank models at build time, not on first request
RUN python -c "from desk import rag; rag.ingest(); rag.search('warm up')"
ENV LLM_PROVIDER=groq LLM_FALLBACK=bedrock DESK_ENV=prod
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "desk.api:app", "--host", "0.0.0.0", "--port", "8000"]
