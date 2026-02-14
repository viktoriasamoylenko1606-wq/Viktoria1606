FROM python:3.12-slim

LABEL maintainer="hotel-news-bot"

WORKDIR /app

# Системные зависимости
RUN apt-get update && apt-get install -y --no-install-recommends \
        tini \
    && rm -rf /var/lib/apt/lists/*

# Python-зависимости
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Код приложения
COPY *.py ./
COPY config.yaml .

# Директории для данных и логов (volume-mount)
RUN mkdir -p /app/data /app/logs

# Не запускать от root
RUN useradd -m botuser
USER botuser

# tini — корректная обработка сигналов
ENTRYPOINT ["tini", "--"]

# По умолчанию — режим scheduler
CMD ["python", "main.py", "--scheduler"]
