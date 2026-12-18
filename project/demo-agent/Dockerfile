FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY payment_service ./payment_service
COPY src ./src

EXPOSE 8002 8003

# Default runs the editable Demo-Agent on port 8002.
# Override CMD to run the separated Payment & Ledger Service:
#   uvicorn payment_service.app:app --host 0.0.0.0 --port 8003
CMD ["uvicorn", "src.app:app", "--host", "0.0.0.0", "--port", "8002"]
