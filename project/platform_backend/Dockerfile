FROM python:3.12-slim

WORKDIR /app
COPY platform_backend/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock
COPY shared /app/shared
COPY harness /app/harness
COPY intelligence /app/intelligence
COPY mocks /app/mocks
COPY platform_backend /app/platform_backend
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "platform_backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
