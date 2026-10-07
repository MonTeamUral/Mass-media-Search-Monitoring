# Министерство экономики: Мониторинг СМИ и поисковых запросов

Прототип системы автоматического мониторинга СМИ, поисковых запросов, новостей, тендеров и отраслевых отчётов с использованием ИИ для выявления значимых событий и формирования сводок для госслужащих.

## 📋 Описание

Система собирает информацию из заданных источников, фильтрует по темам, классифицирует и приоритизирует её с помощью ИИ, а затем формирует понятные сводки с краткими описаниями и ссылками на первоисточники. Схема принятия решений: **ИИ → госслужащий**.


### Компоненты

| Компонент | Стек | Назначение |
|-----------|------|------------|
| **Frontend** | React | Рабочее окно госслужащего и админ-панель настроек |
| **Backend** | Django + DRF | REST API, валидация, бизнес-логика, аудит, работа с БД |
| **Collector** | Java, Spring Boot, Selenium | Сбор данных, парсинг, приведение к единому формату |
| **ai-service** | Python, FastAPI | Обработка через LLM API: классификация, приоритизация, сводки |
| **RabbitMQ** | RabbitMQ | Очередь задач между Collector и ai-service |
| **PostgreSQL** | PostgreSQL | Единое хранилище данных |
| **S3** | MinIO / S3-совместимый | Хранение сырых страниц (планируемая, необязательная доработка) |

## 🔄 Поток данных

1. **Collector** получает настройки парсинга через Backend, периодически собирает данные из источников.
2. Исходные страницы сохраняются в S3 (стадия доработок), распарсенные данные — в PostgreSQL.
3. Collector ставит задачи на обработку страниц в RabbitMQ.
4. **ai-service** читает задачи, вызывает LLM API, формирует результаты обработки.
5. Результаты отправляются в **Backend** для валидации и сохранения.
6. **Frontend** отображает сводки госслужащему, который принимает решение.

## 🚀 Запуск

### Требования
- Docker и Docker Compose

### Быстрый старт

```bash
git clone <repo-url>
cd <project-name>
docker-compose up --build
```

Сервисы будут доступны:
- Frontend: http://localhost:3000
- Backend API: http://localhost:8000
- ai-service: http://localhost:8001
- RabbitMQ Management: http://localhost:15672 (guest/guest)

### Переменные окружения

Создайте `.env` в корне на основе `.env.example`:

```env
POSTGRES_DB=monitoring
POSTGRES_USER=user
POSTGRES_PASSWORD=password
RABBITMQ_DEFAULT_USER=guest
RABBITMQ_DEFAULT_PASS=guest
LLM_API_KEY=your_key_here
LLM_API_URL=https://api.example.com/v1
S3_ENABLED=false
S3_ENDPOINT=http://minio:9000
S3_ACCESS_KEY=minioadmin
S3_SECRET_KEY=minioadmin
```

## 📁 Структура репозитория

```
/
├── frontend/          # React SPA
├── backend/           # Django + DRF
├── collector/         # Java Spring Boot
├── ai-service/        # Python FastAPI
├── infra/             # Docker, nginx, CI/CD, мониторинг, конфиги окружения
├── contracts/         # OpenAPI, AsyncAPI, схемы БД и сообщений, общие DTO
├── docs/              # C4, ADR, диаграммы
└── .github/workflows/ # CI/CD
```