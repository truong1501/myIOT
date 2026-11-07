FROM python:3.13-slim
WORKDIR /app
COPY gateway/ gateway/
RUN pip install --no-cache-dir -r gateway/requirements.txt
ENV PYTHONUNBUFFERED=1
CMD ["python", "gateway/main.py"]
