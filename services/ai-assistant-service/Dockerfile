FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=ai-assistant-service \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken PROMPT_DIR=/app/prompts EVAL_DIR=/app/eval
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && mkdir -p /opt/tiktoken \
 && (python -c "import tiktoken; tiktoken.get_encoding('o200k_base'); tiktoken.get_encoding('cl100k_base')" \
     || echo "WARNING: tokenizer download failed - service will estimate tokens")
COPY app ./app
COPY tests ./tests
COPY pytest.ini requirements-dev.txt ./
RUN useradd -u 10001 -m appuser && mkdir -p /data /app/prompts /app/eval && chown -R appuser /data /app /opt/tiktoken
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=4s --start-period=25s --retries=6 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health', timeout=3).status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
