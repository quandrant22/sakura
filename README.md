# Sakura

[![desktop-ci](https://github.com/quandrant22/sakura/actions/workflows/desktop-ci.yml/badge.svg?branch=master)](https://github.com/quandrant22/sakura/actions/workflows/desktop-ci.yml)
[![securechannel](https://github.com/quandrant22/sakura/actions/workflows/securechannel.yml/badge.svg?branch=master)](https://github.com/quandrant22/sakura/actions/workflows/securechannel.yml)

**Сакура** — персональный мультидевайс-ассистент с единым серверным ядром на VPS и клиентами для Windows (Desktop + Electron UI + расширение браузера), Android/iOS и Wear OS.

---

## Возможности

- **Единое ядро и маршрутизация (`sakura_core/`, `capabilities/`):** общий реестр возможностей для Telegram, голоса, Discord и WebSocket; оркестрация намерений, контекст диалога, проверка ответов и учёт бюджета API (`/budget`, `/diagnostics`).
- **Голос и аудио:** локальное распознавание речи на базе **GigaAM v4** (на ПК и опционально на VPS), адаптивный голосовой буфер и DSP-фильтрация, синтез речи через Gemini Live API (`TTS_MODEL`) с настраиваемым голосом и кэшем.
- **Мультидевайс и защищённый канал (`securechannel/`):** сопряжение устройств (`/pair` по QR/словам), шифрование Noise (`noiseprotocol`, X25519 + ChaCha20-Poly1305), формальная верификация ProVerif и маршрутизация команд между ПК, телефоном и часами.
- **Управление ПК, браузером и файлами (`desktop/`):** локальный и семантический поиск документов (DOCX, XLSX, PPTX, PDF, изображения), выдача и конвертация файлов в PDF, пошаговые действия в окнах и браузере с локальным подтверждением, игровой режим и HUD, встроенная Яндекс.Музыка (волна, синхронизированное LRC-караоке, чарты и станции).
- **Телефон и часы (`mobile/`):** мобильное приложение на React Native / Expo, Phone Agent (доверенные звонки с голосовым подтверждением, отправка вложений `/phone_sendfile`, события календаря `/phone_event`, управление приложениями и громкостью) и интеграция с Wear OS (on-device ML-детектор двойной щепотки, блокировка по гироскопу).
- **Поручения, память и автономность:** составные планы с условиями (`/plan`), личная память владельца и проекты (`/mine`), настраиваемые права автономности (`/autonomy`), проактивные подсказки (`/initiative`), изолированный гостевой режим и самодиагностика (`/selfcheck`).
- **Веб-поиск и интеграции:** метапоиск (Parallel + SearXNG), расписание, Google Calendar, Telegram/Discord-адаптеры и веб-сайт летописи проекта (`site/`).

---

## Структура репозитория

| Каталог | Назначение |
|---|---|
| `sakura_core/` | Серверное ядро: роутер, LLM-оркестрация, память, поручения (`errands`), автономность, поиск, протокол v2, VPS STT |
| `adapters/` | Адаптеры каналов: Telegram, WebSocket, голос, Discord, команды владельца и гостей |
| `capabilities/` | Модули возможностей (управление ПК, музыка, браузер, расписание и др.) |
| `modules/` | Вспомогательные модули (гости, роли, транслитерация, интеграции, режим 18+) |
| `securechannel/` | Криптографический транспорт на Noise и формальные модели ProVerif |
| `desktop/` | Клиент для Windows: Python-ядро (`core/`), Electron/React UI (`ui/`), расширение браузера (`extension/`), тесты (`tests/`) |
| `mobile/` | Мобильное приложение (React Native / Expo) и нативный мост для Android и Wear OS |
| `persona/` | Профиль персонажа и системные промпты |
| `site/` | Сайт-летопись проекта и генераторы медиа |
| `deploy/`, `scripts/` | Конфиги Caddy/SearXNG, скрипты установки и утилиты |
| `docs/`, `desktop/docs/` | Архитектура, протоколы, спецификации устройств, гайды и отчёты |
| `tests/` | Серверные и интеграционные автотесты (`pytest`) |

---

## Быстрый старт (VPS-сервер)

1. Создайте и активируйте виртуальное окружение Python 3.11+ (рекомендуется Python 3.12):

   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

2. Установите зависимости:

   ```bash
   pip install -r requirements.txt
   ```

   Для локального распознавания речи **GigaAM v4** на сервере дополнительно установите совместимую пару `torch`/`torchaudio` для CPU, `ffmpeg` в `PATH` и зависимости из `requirements-stt.txt`:

   ```bash
   pip install -r requirements-stt.txt
   ```

3. Скопируйте [`.env.example`](.env.example) в `.env` и заполните ключи (`TELEGRAM_TOKEN`, `MASTER_ID`, `GEMINI_KEY_1`, `WS_SECRET`, при необходимости `TTS_API_KEY`, `GUEST_API_KEY`, `SEARXNG_URL` и параметры бюджета `SAKURA_API_MONTHLY_USD`).
   - При запуске за Caddy/nginx укажите `WS_HOST=127.0.0.1` (по умолчанию `0.0.0.0`).
   - Файл `.env` никогда не коммитится в репозиторий.

4. Запустите сервер:

   ```bash
   python main.py
   ```

---

## Клиенты экосистемы

- **Desktop (Windows):** запуск через ярлык или `desktop/Sakura.bat`, локальный Electron/React-интерфейс в `desktop/ui` (`npm ci && npm run build`). Подробнее: [desktop/README_RUN.md](desktop/README_RUN.md) и [desktop/docs/ARCHITECTURE.md](desktop/docs/ARCHITECTURE.md).
- **Mobile & Wear OS (Android / iOS):** React Native + Expo в каталоге `mobile/` (для нативных возможностей Phone Agent и Wear OS требуется нативная сборка). Подробнее: [mobile/README.md](mobile/README.md), [docs/PHONE_AGENT.md](docs/PHONE_AGENT.md) и [docs/WATCH_AGENT.md](docs/WATCH_AGENT.md).

---

## Основные команды владельца в Telegram

| Команда | Описание |
|---|---|
| `/selfcheck` | Самодиагностика очереди, генерации/чтения DOCX/XLSX/PPTX/PDF и готовности ПК/телефона |
| `/autonomy` | Настройка 5 разрешений автономности (`send`, `match`, `volume`, `media`, `app`) и отзыв (`/autonomy off`) |
| `/plan ...` | Составные поручения с условиями, поиском на нескольких ПК и в локальных источниках |
| `/find_doc`, `/send_doc`, `/prepare_doc`, `/semantic` | Поиск, уточнение (`/refine`), выдача оригиналов и текстовых PDF с подключённых ПК |
| `/mine` | Личная память владельца, проекты, привычки и контекстные подсказки (`/mine context on`) |
| `/initiative`, `/budget`, `/diagnostics` | Управление проактивностью, учёт месячных расходов API и сводная диагностика |
| `/pair` | Спаривание новых устройств по защищённому каналу |

---

## Тестирование и проверки

```bash
# Серверные и интеграционные тесты
python -m pytest tests/ -q

# Тесты десктопного ядра и агента
python -m pytest desktop/tests/ -q

# Проверка компиляции точки входа
python -m py_compile main.py
```

Для интерфейса `desktop/ui`:

```bash
cd desktop/ui
npm ci
npm run build
npm test
```

---

## Деплой на VPS

Синхронизация с VPS выполняется **строго через Git** (прямое копирование через `scp`/`sftp`/`rsync` запрещено, см. [`.agent/rules/git-deploy-policy.md`](.agent/rules/git-deploy-policy.md)):

1. Прогон локальных тестов (`pytest tests/ desktop/tests/`).
2. Осмысленный коммит в формате Conventional Commits и `git push origin master`.
3. На VPS: `git pull origin master` → `python3 -m py_compile main.py` → `systemctl restart sakura` → проверка `systemctl status sakura` и `git status`.

---

## Документация

- **Автономность, память и поручения:** [docs/AUTONOMY.md](docs/AUTONOMY.md), [docs/ERRANDS.md](docs/ERRANDS.md), [docs/OWNER_MEMORY.md](docs/OWNER_MEMORY.md), [docs/PROACTIVITY.md](docs/PROACTIVITY.md), [docs/WORKFLOW.md](docs/WORKFLOW.md)
- **Устройства и безопасность:** [docs/PC_AGENT_AUDIT.md](docs/PC_AGENT_AUDIT.md), [docs/PHONE_AGENT.md](docs/PHONE_AGENT.md), [docs/WATCH_AGENT.md](docs/WATCH_AGENT.md), [docs/TRUSTED_CALLS.md](docs/TRUSTED_CALLS.md), [docs/RUNBOOK_MULTIDEVICE.md](docs/RUNBOOK_MULTIDEVICE.md)
- **Desktop и протоколы:** [desktop/docs/ARCHITECTURE.md](desktop/docs/ARCHITECTURE.md), [desktop/docs/PROTOCOL.md](desktop/docs/PROTOCOL.md), [desktop/docs/GUIDED_WINDOWS.md](desktop/docs/GUIDED_WINDOWS.md), [desktop/docs/OWNER_JOBS.md](desktop/docs/OWNER_JOBS.md), [desktop/docs/YANDEX_API.md](desktop/docs/YANDEX_API.md)
- **Поиск, зрение и расписание:** [docs/SEARCH.md](docs/SEARCH.md), [docs/CROSS_SEARCH.md](docs/CROSS_SEARCH.md), [docs/VISION.md](docs/VISION.md), [docs/SCHEDULE.md](docs/SCHEDULE.md)
