FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bridge ./bridge
RUN useradd --uid 1000 --no-create-home bridge && mkdir -p /data/ota && chown bridge /data/ota
USER bridge
EXPOSE 8443
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "bridge.main"]
