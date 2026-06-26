FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p reports

ENV PROMETHEUS_URL=http://localhost:9090
ENV CLOUD_PROVIDER=GCP
ENV IN_CLUSTER=false

EXPOSE 5000

CMD ["python", "app.py"]
