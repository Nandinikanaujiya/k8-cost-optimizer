FROM python:3.11-slim

WORKDIR /app

RUN groupadd -r appuser && useradd -r -g appuser appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py cli.py ./
COPY modules/ ./modules/
COPY templates/ ./templates/
RUN mkdir -p reports && chown -R appuser:appuser /app

USER appuser

ENV PROMETHEUS_URL=http://prometheus-server.monitoring.svc:9090
ENV CLOUD_PROVIDER=GCP
ENV IN_CLUSTER=false
ENV PORT=5000

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:5000/health')" || exit 1

CMD ["python", "app.py"]
