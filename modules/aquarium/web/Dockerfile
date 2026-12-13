FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py lights.py auth.py apply.py jarvis_settings.py secrets_store.py ai_data.py fw_upload.py ./
COPY static ./static
RUN useradd --uid 1000 --no-create-home web && mkdir /data && chown web /data
USER web
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "app.py"]
