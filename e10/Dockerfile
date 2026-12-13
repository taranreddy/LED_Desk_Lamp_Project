FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY prod.py thermal.py telemetry.py ./
COPY e10/producer.py ./producer.py

CMD ["python", "producer.py"]
