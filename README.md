# Hotel News Telegram Bot

Бот ежедневно собирает отельные/гостиничные новости из RSS-фидов и веб-страниц,
ранжирует по релевантности и отправляет **ТОП-5 новостей дня** в Telegram-чат
в 10:00 по Europe/Berlin.

## Структура проекта

```
├── main.py               # Точка входа (CLI + scheduler)
├── config.yaml           # Источники, ключевые слова, параметры
├── models.py             # Dataclass Article
├── news_fetcher.py       # Сбор новостей (RSS + web)
├── ranker.py             # Ранжирование по score
├── summarizer.py         # Саммари (rule-based / LLM)
├── storage.py            # SQLite — дедупликация, история
├── telegram_sender.py    # Отправка в Telegram
├── requirements.txt
├── .env.example
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## Быстрый старт

### 1. Клонирование и установка

```bash
git clone <repo-url> && cd hotel-news-bot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Настройка окружения

```bash
cp .env.example .env
# Отредактируйте .env — укажите токен бота и chat_id
```

| Переменная           | Обязательна | Описание                              |
|----------------------|-------------|---------------------------------------|
| `TELEGRAM_BOT_TOKEN` | да          | Токен Telegram-бота (@BotFather)      |
| `TELEGRAM_CHAT_ID`   | да          | ID чата/канала для отправки           |
| `OPENAI_API_KEY`     | нет         | Для LLM-саммари через OpenAI          |
| `ANTHROPIC_API_KEY`  | нет         | Для LLM-саммари через Anthropic       |

### 3. Настройка источников

Отредактируйте `config.yaml` — добавьте/удалите RSS-фиды и веб-источники,
скорректируйте ключевые слова и веса.

### 4. Запуск

**Однократный запуск** (сбор + отправка):

```bash
python main.py
```

**Встроенный планировщик** (APScheduler, ежедневно в 10:00 Europe/Berlin):

```bash
python main.py --scheduler
```

## Запуск через cron (рекомендуется для production)

```bash
crontab -e
```

Добавьте строку (10:00 Europe/Berlin):

```cron
SHELL=/bin/bash
0 10 * * * cd /path/to/hotel-news-bot && TZ=Europe/Berlin /path/to/.venv/bin/python main.py >> /path/to/logs/cron.log 2>&1
```

> **Примечание**: `TZ=Europe/Berlin` гарантирует корректное время с учётом
> перехода на летнее/зимнее время.

## Docker

### Сборка и запуск

```bash
docker compose up -d --build
```

Контейнер запустится с APScheduler и будет отправлять дайджест ежедневно.

### Однократный запуск в Docker

```bash
docker compose run --rm hotel-news-bot python main.py
```

### Volumes

| Путь в контейнере | Назначение           |
|--------------------|-----------------------|
| `/app/data`        | SQLite-база данных    |
| `/app/logs`        | Файлы логов           |
| `/app/config.yaml` | Конфигурация (ro)     |

## Как работает ранжирование

Каждая новость получает числовой **score** на основе:

- **Ключевые слова** — совпадения из групп (`events`, `openings`, `operators`,
  `analytics`, `general_hotel`) с весами от 1 до 5
- **Гео-фильтр** — бонус за упоминание Москвы, Петербурга, России
- **Свежесть** — +5 за новости последних 24 ч, +2 за 24–48 ч
- **Стоп-слова** — штраф за нерелевантные темы (казино, букмекеры)

Если за 24 часа найдено менее 5 новостей, окно автоматически расширяется до 48 ч.

## Саммари

По умолчанию используется **rule-based** экстрактивный саммари (первые 2–3
предложения из текста новости). Если задан `ANTHROPIC_API_KEY` или
`OPENAI_API_KEY` — будет использован LLM для генерации краткого пересказа
на русском языке деловым стилем.

## Логирование

Логи пишутся в `stdout` и в файл `logs/bot.log`. Уровень настраивается
в `config.yaml` → `logging.level`.
