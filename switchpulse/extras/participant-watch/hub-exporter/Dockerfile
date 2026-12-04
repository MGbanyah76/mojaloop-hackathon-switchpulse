FROM python:3.12-slim
RUN pip install --no-cache-dir prometheus_client requests pyyaml
COPY exporter.py /app/exporter.py
CMD ["python", "/app/exporter.py"]
