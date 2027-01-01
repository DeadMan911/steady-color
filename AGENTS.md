# Правила агентов — resolve-color-setup (SteadyColor for Resolve)

Дополняют `PROMPT.md` (миссия, границы, жёсткие правила). Загружаются автоматически
для сессий в этой папке.

## Маршрутизация моделей и делегирования (решение владельца 2026-12-08; обновлено 2026-12-22)

1. Приоритетный провайдер — **opencode-go** (Go Plus) — **только топ-5**: `opencode-go/glm-5.3-flash`,
   `opencode-go/glm-5.3`, `opencode-go/qwen3.7-plus`, `opencode-go/deepseek-v4.1-flash` (DeepSeek 1214).
2. Планирование / архитектура / комитет / аудит: `opencode-go/glm-5.3` (Go Plus);
   контрастный второй член комитета: `opencode-go/qwen3.7-plus` (Go Plus).
3. Реализация / многошаговые правки: `opencode-go/deepseek-v4.1-flash` (1214, Go Plus; резерв — OpenRouter 1214).
   Инвентаризация / массовые задачи / fast-fix: `opencode-go/glm-5.3-flash` (Go Plus).
4. **OpenRouter — второй paid-провайдер** (не только fallback): `openrouter/deepseek/deepseek-v4.1-flash-1214`
   (1214 в обоих), `openrouter/qwen/qwen3.7-flash` (быстрые аудиты/fast), `openrouter/inclusionai/ling-3.1-flash`
   (второй аудит), `openrouter/z-ai/glm-5.4` (planning), `openrouter/qwen/qwen4-max`, `openrouter/qwen/qwen3.8-flash`,
   `openrouter/anthropic/claude-opus-5.6` / `claude-sonnet-5.6` (вручную, не трогать).
   **GLM-5.4, Qwen4-Max, Qwen3.8-Flash — не использовать на Go Plus (только OpenRouter).**
   **ChatGPT Plus (провайдер `openai`):** `gpt-6.3-astra` — сложные задачи/аудит/архитектура; `gpt-6.2-sol` — средние; `gpt-6.1-terra` — лёгкие/частые; `gpt-6-luna` — массовые/fallback ($20/мес, лимиты 5ч/неделя).
   Бесплатные модели — как есть; новые провайдеры не подключаем.
5. **oMLX (локальные модели) — только крайний резерв** при недоступности
   opencode-go/OpenRouter/free. Не использовать для комитетов, аудитов,
   архитектуры и синтеза. Если делегат развернул вложенных агентов с oMLX —
   прервать и направить работать напрямую.
6. Дорогие модели (Opus/Sonnet 5.5/5.6 и т.п.) — только вручную по явному запросу владельца.
7. Член комитета анализирует доказательную базу **сам**: вложенные
   комитеты/сабагенты запрещены; вердикт — один прямой ответ.
7. **Отозванные модели (решение владельца 2026-12-08):** `omlx/Qwen3.6-35B-A3B`
   больше не использовать — в комитете по ICS/IG её вердикт опровергнут
   (ложные «критические дефекты» Lua-скрипта). Профиль
   `implementation (Qwen3.6-35B)` удалён из Paseo глобально, модель убрана из
   списков провайдеров `opencode` / `opencode-free` / `opencode-free-orch`.
   Другие oMLX-модели остаются доступны (резерв, vision, fast-fix).

## Публикация — только через центр `Publisher` (владелец, 2026-12-12)

- Публикация во всех источниках распространения (YouTube / Telegram / Instagram / VK / сайт /
  GitHub-релизы / донаты / отзывы) — **только через центр `~/Development/Publisher/`** (skill `publisher`).
- Слова владельца **«пуш», «публикуй», «опубликуй», «выложи», «залей»** = команда публикации через центр:
  проект передаёт материал центру по `~/Development/Publisher/templates/PUBLISH-HANDOFF.md`, центр
  публикует по `~/Development/Publisher/CONTENT_CALENDAR.md` и явному OK владельца.
- Каналы/доступы: `Publisher/CHANNELS.md`; реестр проектов: `Publisher/PROJECTS.md`;
  устройство центра: `Publisher/docs/PUBLISHING-ARCHITECTURE.md`.
- Секреты — вне репозитория (пути в `Publisher/CHANNELS.md`), значения никогда не в git и не в отчётах.
- Медиа — вне репозиториев: `~/Development/Content/<project>/<source>/<YYYY-MM-DD>/`.

## Сборка и пол macOS (урок 2026-12-14, отзыв 0.2.13)

- Собирать только из проектного `.venv` на **uv-managed CPython** (`uv venv --python 3.12`).
  Homebrew `python@3.12` в venv даёт `libpython` minos 27.0 — бандл не запустится ниже macOS 27.
- PySide6 запинен `==6.9.3` (`pyproject.toml`): abi3-модули 6.12.x несут minos 26.0 (фреймворки
  Qt 14.4 — не ориентир). Не повышать пин без инвентаризации minos готового бандла.
- Перед релизом: инвентаризация `LC_BUILD_VERSION` minos всех Mach-O в `.app`
  (`otool -l`/`vtool`) — максимум ≤ заявленного пола macOS 15+. Метод и грабли —
  `docs/version-matrix.md` §5 (проба 7), skill `release-app-audit`.
- DMG собирать **только** `tools/build_dmg.py` (ярлык `Applications` + двуязычный
  `УСТАНОВКА-INSTALL.html` RU/EN + пересчёт `SHA256SUMS.txt`); голый
  `hdiutil create -srcfolder` запрещён — первая DMG 0.2.15 случайно вышла так
  (исправлено перепаковкой штатным скриптом, ассет на релизе заменён; бинарь
  приложения не менялся). Полный флоу: `build_app.py` → `build_dmg.py`.
- Подпись/нотаризация встроены в `tools/build_dmg.py` (`tools/apple_notarize.py`,
  `tools/entitlements.plist`): Developer ID Application + hardened runtime + timestamp,
  DMG notarytool submit/staple/validate; env `STEADYCOLOR_APP_SIGN_IDENTITY`,
  `STEADYCOLOR_NOTARY_PROFILE` (default `AC_NOTARY`), локально
  `STEADYCOLOR_SKIP_NOTARIZE=1` / `STEADYCOLOR_SKIP_SIGN=1`; ошибка нотаризации —
  fail-closed. Стандарт: `Publisher/docs/MACOS-SIGNING-NOTARIZATION.md`.
- **Штатные сборочные скрипты не обходить никогда** — ни одной ручной заменой
  «побыстрее» (прямое указание владельца 2026-12-14 после ручного DMG в обход
  `build_dmg.py`). Только canonical-флоу проекта, без исключений.
