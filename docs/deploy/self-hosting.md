# Развёртывание StreamCut на своём сервере

Пошаговая инструкция для команды, которая разворачивает StreamCut у себя.
Все переменные окружения с пояснениями — в [`.env.example`](../../.env.example).

## Что понадобится

| | Без GPU (через API) | С GPU (локальная транскрипция) |
|---|---|---|
| ОС | Linux, macOS или Windows с Docker Desktop | Linux с видеокартой NVIDIA |
| Docker | Docker Engine + Compose v2 | то же + [nvidia-container-toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) |
| Видеокарта | не нужна | NVIDIA с 8+ ГБ видеопамяти, драйвер с поддержкой CUDA 12.8 |
| Диск | 50+ ГБ | 100+ ГБ (образ воркера ~21 ГБ, модели Whisper ~3 ГБ, скачанные стримы) |
| Ключи | `OPENAI_API_KEY` (или Groq + OpenRouter) | для анализа — OpenAI, OpenRouter, Gemini или свой Ollama |

Скачанные стримы занимают много места (на нашем сервере — до 50 ГБ в сутки при активной работе).
Очистку настраивает `FILE_MAX_AGE_HOURS` (по умолчанию 24 ч).

## 1. Получить код

```bash
git clone https://github.com/Progery222/StreamCut.git
cd StreamCut
```

## 2. Настроить окружение

```bash
cp .env.example .env
```

Минимум, который нужно поменять в `.env`:

1. `OPENAI_API_KEY` — свой ключ OpenAI. Вместо OpenAI можно:
   - транскрипция через Groq: `TRANSCRIPTION_PROVIDER=groq` и `GROQ_API_KEY`;
   - анализ через OpenRouter: `LLM_BASE_URL=https://openrouter.ai/api/v1`, `LLM_API_KEY`,
     `ANALYZER_OPENAI_MODEL=vendor/model`.
2. `JWT_SECRET` — сгенерировать:
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
3. На сервере: `APP_ENV=production`, `APP_BASE_URL` и `CORS_ORIGINS` — публичный адрес,
   например `https://streamcut.example.com`.

Важно: `docker-compose.yml` сначала читает `.env.production` (шаблон с заглушками в git), потом `.env`.
Ключи, которыми не пользуетесь, оставляйте в `.env` пустыми — не удаляйте строки, иначе подставится заглушка.

Ключи заводите свои. Не передавайте ключи в мессенджерах и почте — только через менеджер паролей.

## 3. Запустить

### Вариант А: без GPU (для пробы и небольшой нагрузки)

```bash
docker compose up -d --build
```

Этот режим собран для разработки: код бэкенда монтируется в контейнер, сервер перезапускается
при изменении файлов. Транскрипция идёт через API (`TRANSCRIPTION_PROVIDER=openai` или `groq`).

### Вариант Б: сервер с GPU (как у нас в проде)

В `.env`:

```bash
TRANSCRIPTION_PROVIDER=local
WHISPER_MODEL=large-v3
USE_GPU_ENCODER=true
```

Запуск через скрипт (проверяет Docker, GPU, `.env`, свободное место и память):

```bash
./scripts/deploy.sh            # или --dry-run, чтобы только проверить
```

или вручную:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d --build
```

`docker-compose.prod.yml` убирает режим разработки и добавляет лимиты памяти и CPU
(`*_MEM_LIMIT`, `*_CPUS` в `.env` — подберите под свой сервер).

Первая сборка GPU-образа занимает 15–20 минут, модель Whisper скачивается при первой задаче.

`docker-compose.coolify.yml` — конфигурация нашего сервера (жёсткие пути хоста, внешняя сеть).
Не используйте его.

## 4. Проверить

```bash
docker compose ps
curl http://127.0.0.1:8092/api/health      # {"status":"ok","version":"1.0.0"}
docker compose logs -f backend worker
```

Интерфейс: `http://<сервер>:8092`, API-документация: `http://<сервер>:8092/docs`.

Первый пользователь регистрируется на странице входа (или `POST /api/auth/register`).

## 5. Выставить наружу

- Регистрация открыта любому, у кого есть адрес. Не публикуйте сервис в интернет без защиты
  на входе: VPN, Cloudflare Access, basic auth на reverse proxy и т. п.
- HTTPS делайте на reverse proxy (Caddy, nginx, Cloudflare Tunnel) перед портом `8092`.
- Порт бэкенда `18003` по умолчанию слушает только `127.0.0.1` — так и оставьте. Redis наружу не публикуется.

## Дополнительно (необязательно)

- **MinIO / S3** — хранить готовые шортсы в бакете вместо локального диска: блок `MINIO_*` в `.env`.
  Своего MinIO в compose нет, нужен внешний.
- **Rumble за Cloudflare** — если Rumble отвечает 403, поднимите FlareSolverr и укажите `FLARESOLVERR_URL`:
  ```bash
  docker run -d --name flaresolverr --network streamcut_net --restart unless-stopped \
    ghcr.io/flaresolverr/flaresolverr:latest
  ```
  затем в `.env`: `FLARESOLVERR_URL=http://flaresolverr:8191/v1`, и `docker compose up -d`.
- **Локальная папка со стримами** — `LOCAL_VIDEO_DIR` и `LOCAL_OUTPUT_DIR`, см. раздел «Local folder mode» в README.
- **Водяной знак** — включается, если есть файл `storage/rumble_logo.png`; текст — `WATERMARK_TEXT`
  (сейчас там значение нашего клиента, замените).
- **Публикация в YouTube/TikTok** — OAuth-роутер в коде есть, но не подключён в `backend/main.py`;
  ключи `YOUTUBE_*`, `TIKTOK_*` пока не нужны.

## Обновление

```bash
git pull
docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.prod.yml up -d --build
```

Данные (Redis, `storage/`) лежат в томах и каталогах на хосте и при пересборке не теряются.

## Если что-то не работает

| Симптом | Где смотреть |
|---|---|
| Задачи висят в очереди | `docker compose logs worker` — воркер не стартовал или нет ключа провайдера |
| `401` / `invalid api key` в логах | ключ не задан в `.env`, подставилась заглушка из `.env.production` |
| Воркер не видит GPU | `docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu22.04 nvidia-smi` |
| Rumble: 403 | нужен FlareSolverr (см. выше) |
| Бэкенд не стартует с `JWT_SECRET must be changed` | при `APP_ENV=production` задайте свой `JWT_SECRET` |
| Кончается диск | уменьшите `FILE_MAX_AGE_HOURS`, почистите `storage/downloads` |
