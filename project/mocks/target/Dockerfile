FROM python:3.12-slim

WORKDIR /app
COPY mocks/target/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock
COPY mocks /app/mocks
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
EXPOSE 8001
CMD ["python", "-m", "uvicorn", "mocks.target.app:app", "--host", "0.0.0.0", "--port", "8001"]
