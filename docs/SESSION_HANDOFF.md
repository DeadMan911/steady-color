# SESSION HANDOFF — SteadyColor for Resolve

## 2027-01-01 — SteadyColor 1.0.1: подписана Developer ID, нотаризована Apple (собран, передан в Publisher)

- Версия 1.0.1 (ранее не публиковалась; функции не менялись). Сборка: `tools/build_dmg.py` (без SKIP-переменных):
  - приложение подписано Developer ID Application + hardened runtime + timestamp + entitlements,
    нотаризовано Apple (zip) → `Accepted`, stapled и validate (`submission id 6bc1223f-a9de-4b56-b78e-c571fd8c055f`);
  - DMG подписан Developer ID, нотаризован → `Accepted`, stapled и validate (`submission id 1c48a59b-e9b3-483c-8608-3cb8c733295f`).
- В `tools/build_dmg.py`/`tools/apple_notarize.py` добавлена нотаризация+staple самого приложения
  (`notarize_app`, `finalize_app`, fail-closed) — чтобы `SteadyColor.app.zip` содержал notarized+stapled .app;
  Finder-раскладка повторно скрывает панели и подтверждает bounds 900×680 после `update` (правило 27).
- Фон DMG: подпись только EN `Drag to Applications` под стрелкой и рамки-карточки 168×168 вокруг иконок
  (`tools/make_dmg_background.py`, перегенерированы PNG; как SteadyTakes b234 — подписи ниже линий рамок).
- Гайд `tools/dmg_install_guide.html` (RU/EN, как SteadyCard 74b3caa): «Перетащите в „Программы“ → откройте
  SteadyColor из „Программ“ — готово» (+ при первом запуске macOS может спросить подтверждение — нажмите «Открыть»);
  без правого клика/Gatekeeper/ad-hoc/xattr/Терминал; сведения про Resolve сохранены.
  README (бейдж 1.0.1, установка, подпись) и CHANGELOG [1.0.1] обновлены.
- Артефакты `tools/builds/v1.0.1/`: `SteadyColor.app.dmg` 34 330 675 Б sha256
  `fe5ee36db1e033f7f149f16c4ad1758ba7cfc40c2104c4ad612bca885d8d6cf9`; `SteadyColor.app.zip` 34 342 341 Б sha256
  `ec947dbade44b312d559c1d32dfb9e72e602f7ce8e40d5b161fca50a28ea3521`; `SHA256SUMS.txt` обновлён.
- Проверки: pytest 173 passed; ruff check/format, mypy clean; `codesign --verify --deep --strict` PASS (app и app из zip);
  `spctl` app/DMG/app из zip — `accepted`, `source=Notarized Developer ID`; `stapler validate` PASS (app, DMG, app из zip);
  `hdiutil verify` VALID; minos 41 Mach-O max 12.0 (≤ macOS 15+); запуск копии с `com.apple.quarantine` — OK (Open + App Translocation);
  DMG-окно в Finder: bounds 213,100,1113,780 (900×680), statusbar/toolbar/pathbar=false, icon 160, text 15, позиции
  230,260 / 670,260 / 450,500; скриншот `Content/steadycolor/github/2027-01-01/dmg-window.png`. Resolve не трогали (не подключались).
- Staging/handoff: `Content/steadycolor/github/2027-01-01/` (`PUBLISH-HANDOFF.md`, `RELEASE-NOTES-v1.0.1.md`);
  публикация передана агенту центра Publisher.

## 2027-01-01 — подпись Developer ID и нотаризация в build_dmg.py

- `tools/apple_notarize.py` (helper: поиск identity `security find-identity -v -p basic`, подпись .app внутри-наружу с hardened runtime/`--timestamp`/entitlements, подпись DMG, `notarytool submit --wait` → `status: Accepted` → `stapler staple/validate`, fail-closed) и `tools/entitlements.plist` (`allow-unsigned-executable-memory`, `disable-library-validation`).
- `tools/build_dmg.py`: подписывает .app перед упаковкой, проверяет `hdiutil verify` до подписи, подписывает/нотаризует/степлит временный UDZO до замены итогового DMG (при ошибке — exit non-zero, прежний DMG не тронут), пересчитывает zip+SHA256SUMS. Env: `STEADYCOLOR_APP_SIGN_IDENTITY`, `STEADYCOLOR_NOTARY_PROFILE` (default `AC_NOTARY`), `STEADYCOLOR_SKIP_NOTARIZE=1`, `STEADYCOLOR_SKIP_SIGN=1`; нет identity → warning+unsigned как раньше; профиль недоступен → warning, DMG подписан, но не нотаризован.
- Тесты: `tests/test_build_tools.py` (26 тестов, codesign/notarytool/hdiutil замоканы, реальная нотаризация не запускалась); всего 169 passed, ruff check/format, mypy clean. Реальная подпись (Developer ID, hardened runtime, timestamp, entitlements) проверена на временной копии `.app` и DMG — `codesign --verify --deep --strict` PASS; нотаризация не проверялась (за головным агентом).
- Документация: README (раздел «Сборка DMG: подпись Developer ID и нотаризация»), AGENTS.md.

Обновлено: 2026-12-23. Статус: **v1.0.0 STABLE** (см. ниже). Предыдущая: **v0.2.15 STABLE** (гейт compat под PySide6 6.9.3; проверена владельцем 2026-12-14) — публикация через Publisher: GitHub Latest + сайт RU/EN + TG + VK (ссылки/id — `CONTENT_CALENDAR.md` центра, источник правды); **v0.2.13 отозвана везде** (GitHub релиз и тег удалены — 404; TG msg 53 удалён; VK-пост 12 неудаляем community-ключом — recall-комментарий 16). **0.2.14 отозвана** по слову владельца («оставить только свежую»): GitHub релиз+тег удалены (404, локальный тег тоже), TG msg 56 удалён, VK-пост 15 — recall-комментарий 18. Остался только свежий stable 0.2.15 (тег `v0.2.15`, origin). **Очистка репозитория 2026-12-23**: удалены устаревшие dev-теги (v0.1.0-dev … v0.2.9-dev) и их релизы, оставлены только v0.2.15 и v1.0.0 (GitHub), локальные теги удалены, оставлены только v0.2.15 и v1.0.0, старый билд v0.2.9-dev удалён, оставлены только v0.2.15 и v1.0.0 (локально). Локально сборки v0.2.15 и v1.0.0 (правило владельца: каждая пересборка = новый номер версии); старый v0.2.9-dev удалён при очистке. Гейты зелёные: **141 тест**, ruff check/format, mypy.
Ссылки/статусы публикаций — `CONTENT_CALENDAR.md` центра (источник правды).

## 2026-12-23 — 1.0.0, ПРИНЯТА владельцем и ОПУБЛИКОВАНА

- Публикация: GitHub Release `v1.0.0` (Latest), https://steadytakes.com/tools.html (RU/EN), Telegram `t.me/steadytakes/74`, VK `wall-244135362_30`.
- Код в `main`; рабочая копия `*-graphite` и ветка `feature/graphite-ui` удалены.

- Ветка `feature/graphite-ui`: новое окно в стиле SteadyTakes 3.0 (`app/steady_ui.py`, `theme.py`,
  `icons.py`; одинаковые файлы в SteadyColor и SteadyCard, источник темы — SteadyTakes 3.0.0 `15d77b1`).
- Вид и значок утверждены владельцем 2026-12-23; тема «Аврора» не нужна (решение владельца).
- Режим: «Только проверить» = не писать; «Записывать в проект» = `apply_enabled=True`, `dry_run=False`.
- Сборка `tools/builds/v1.0.0/`, DMG sha256 `aff05d9e…6a07e2c0`; 143 теста, minos ≤ 12.0, подпись ad-hoc.
- Не проверено: живой Resolve. Снимки окна: `tools/capture_gui.py` → `docs/mockups/app_v1_0_*.png`.

## 2026-12-28 — 1.0.1, установщик/DMG в стиле SteadyTakes (собран локально, не публиковался)

- Версия 1.0.1 (`pyproject.toml`, `src/steadycolor/app/version.py`); код в `main`, тег не проставлен.
- Установщик/DMG переведён на стиль SteadyTakes Build 204 / D57 (как в SteadyCard 1.0.1):
  тёмный графитовый фон 900×652 + `@2x` (`tools/make_dmg_background.py`, за коммитами `tools/dmg_background.png`, `tools/dmg_background@2x.png`), иконки 160 pt, текст 15 pt, окно 900×680 без прокрутки; `SteadyColor.app` {230,260}, `Applications` {670,260}, гайд `УСТАНОВКА-INSTALL.html` {450,500}.
- `tools/build_dmg.py` переработан: выделенный UDRW-образ → AppleScript-разметка Finder (сохраняет `.DS_Store`) → сжатый UDZO; при каждом запуске отмонтируется старый образ с таким же volname (урок SteadyTakes b210); проверяется наличие `.DS_Store` после разметки; `SHA256SUMS.txt` пересчитывается для zip + dmg.
- Гейты: `hdiutil verify` → VALID; DMG содержит `.background/*.png` + `.DS_Store`; zip, `.app`, `SHA256SUMS.txt` в `tools/builds/v1.0.1/`; ad-hoc подпись остаётся, нотаризация — в бэклоге (пункт 8).

## Что изменилось после v0.2.0-dev (сессии 08–10.12)

- **v0.2.1-dev** — DMG-упаковка с двуязычной HTML-инструкцией установки
  (RU/EN), ярлык Applications; `CHANGELOG.md` (Keep a Changelog, RU+EN —
  зеркало GitHub-релизов); `LICENSE` (free beta, source-visible).
- **v0.2.2–v0.2.4-dev** — i18n-доделки: язык по умолчанию = системный
  (опция в настройках), fallback на EN при неизвестной локали,
  миграция legacy `ru` → system.
- **v0.2.5-dev** — переименование проекта и приложения
  **ColorSetup → SteadyColor** (бандл, сборки, релизные теги).
- **v0.2.6-dev** — donation-промпт при закрытии окна (порт SteadyCard D21);
  опубликованная сборка не содержит D33-фикса (donate умирает при Cmd+Q).
- **v0.2.7-dev** — D33 (перехват Quit + `setQuitOnLastWindowClosed(False)`)
  и закрытие находок глубокого гейта 2026-12-10: ledger при частичной записи,
  guard на undo, устойчивость детекторов, cancel воркера при закрытии, EN-доперевод,
  честный `sync_core --check`. Отчёт: `reports/GATE-DEEP-AUDIT-2026-12-10.md`.

## Что готово (актуальное состояние)

- **Релиз**: https://github.com/DeadMan911/steady-color/releases/tag/v1.0.0
  (Latest; ассеты `SteadyColor.app.dmg`, `SteadyColor.app.zip`, `SHA256SUMS.txt`;
  сборка лежит также в `tools/builds/v1.0.0/`, ad-hoc подпись, `codesign --verify`
  passes). Предыдущий стабильный — v0.2.15. Старые dev-релизы (v0.1.0-dev…v0.2.9-dev)
  удалены с GitHub 2026-12-23 при очистке; на NAS сохранён их git-bundle.
  Ветка `feature/graphite-ui` и рабочая копия `*-graphite` удалены.
- **v0.2.9-dev** — цикл расширения модельного ряда (разведка NAS): DJI-дроны с djmd
  (Mavic 3 Pro, O4P/Avata 2; фикс ложного D-Cinelike), запись `Rec.709` для Panasonic
  Cinelike-D, точная причина skip Sony Cine4; правки по живым пробам на проекте
  владельца: D-Log M → пресет `Rec.709 (Scene)` (чинит загрязнённую IG), откат
  по форме значения, журнал сливается между запусками. Отчёт:
  `reports/CAMERA-EXPANSION-RESEARCH-2026-12-12.md`. Сборка локальная, не опубликована.
- **v0.2.14 STABLE** (2026-12-14) — пересборка 0.2.13 из правильного venv:
  два дефекта пола — старый `.venv` на Homebrew `python@3.12` (minos 27.0)
  и abi3-модули PySide6 6.12.x (minos 26.0; dev-venv SteadyTakes сейчас на
  той же 6.12.0 — не эталон). Новый `.venv` — uv managed CPython 3.12.16
  (minos 11.0) + PySide6 6.9.3 как в SteadyTakes stable 2.1.0 (macOS 14+);
  все компоненты бандла minos ≤ 12.0 по `LC_BUILD_VERSION` — заявленные
  macOS 15+ соблюдаются. Опубликована 2026-12-14 через Publisher
  (GitHub Latest + сайт RU/EN + TG 56 + VK 15); 0.2.13 отозвана везде
  (GitHub релиз+тег удалены, TG 53 удалён, VK 12 — recall-комментарий 16).
  Ссылки/статусы — `CONTENT_CALENDAR.md` центра.
- **v0.2.13 STABLE** (2026-12-14) — стабильная сборка кода линии
  0.2.13-dev; релиз/сайт — через центр Publisher (статусы и ссылки —
  `CONTENT_CALENDAR.md` центра). **⚠️ Отозвана 2026-12-14** (дефект пола macOS — см. 0.2.14 выше). По указанию
  владельца: `s-cinetone/rec709` и стандартный rec709 больше не skip, а
  явный пресет `Rec.709 (Scene)` (проба 6: запись с импортёрского и
  Project-состояний, readback `Rec.709 (Scene)`+IG `Rec.709` точный).
  Импортёрские клипы → «уже верно» без записи; Project-клипы получают
  запись явно (проектный input-space не протекает). Cine2/Cine4-709 и
  HLG-на-709 — по-прежнему skip.
- **v0.2.12-dev** (2026-12-14, локально, не опубликована; supersedes
  неопубликованные сборки 0.2.11-dev) — фикс по живому
  скриншоту владельца: readback-нормализации `S-Gamut/S-Log`+PQ-импортёрское
  состояние распознаются как «уже верно» (запись применялась, но пере-скан
  планировал повторно); миграция QSettings (Canon принудительно выкл. в
  ≤0.2.9 → авто-включение один раз, схема v3); CRM-детект по расширению
  (Adobe/Apple + импортёр Resolve), MXF — skip. Откат — пакетами
  последнее-применение-первым (журнал batches; `Project` API не пишет —
  перепроверено пробой 5, timeline `colorSpaceInput` — только дефолт).
  0.2.10-dev ниже — superseded.
- **v0.2.10-dev** (2026-12-14, локально, не опубликована) — скан всего
  `camera-test-sources`: новый детектор **Canon** (`uuid/CNOP` CNLG/CNLC,
  R5 Mark II/C80) → пары Canon Log 2/3 (живые пробы на дублях в проекте
  владельца, оригиналы не тронуты); HDR-пресеты `Rec.2100 HLG`/`Rec.2100 ST2084`
  для Sony/Canon HLG/PQ (NRT/colr); точные skip-причины для S-Cinetone/Cine2/
  Cine4 (rec709-семейство, точной пары нет) и HLG-OOTF на Rec.709. CRM/MXF —
  gap (гамма в закрытых метаданных). Гейты: 133 теста, ruff, mypy — зелёные;
  сборка `tools/builds/v0.2.10-dev/` (codesign/shasum/offscreen OK).
  Живая проверка приложением на polluted Mavic 3 Pro — по-прежнему pending.
- **Код**: ветка `main`, HEAD — цикл расширения камер + bump v0.2.9-dev (локально,
  не запушен); гейты — 122 теста, ruff check/format, mypy: зелёные.
- **Вендоры (детект + запись)**: Sony (NRT XML), Panasonic (P2 XML), DJI (keys + djmd;
  D-Log M → пресет `Rec.709 (Scene)` с 2026-12-12 вместо бывшего гибрида `DJI D-Gamut`),
  Blackmagic RAW (только детект —
  Resolve ставит поколение сам). Все подтверждены живыми образцами (version-matrix §5.1).
- **colr/CICP** («Теги контейнера», ISO 23001-8): детект + запись `Rec.2020 (Scene)`
  для Rec.2020 SDR — ✅ проверено живьём на iPhone HDR-образце (2026-12-08,
  version-matrix §5.1); прочие пары — skip с причиной. Стоит последним в реестре,
  vendor-детекторы всегда приоритетнее.
- **GUI**: RU/EN живой переключатель (по умолчанию — системный язык, fallback EN);
  только видеофайлы в превью; инспектор метаданных по клику (Съёмка WB/объектив/ISO/дата —
  лениво; Формат с битностью/субдискретизацией/битрейтом/контейнером; Камера; Цвет) —
  панель вплотную к окну, у выбранной строки; «О программе» с ссылками (репозиторий,
  релиз, SteadyTakes); donation-промпт при закрытии; защита целостности
  (tamper → блокируются Apply **и** Undo); акцентные заголовки секций; иконка
  (гамут-треугольник, полный icns, выбрана комитетом — тай-брейкер qwen4-max).
- **Аудиты**: glm-5.3 (полный), qwen3.7-plus (контраст), qwen4-max (глубокий гейт
  2026-12-10, вердикт NO-SHIP до закрытия P1-1/P1-2) — все находки P1/P2 закрыты
  в v0.2.7-dev и перепроверены пробами аудитора; отчёт —
  `reports/GATE-DEEP-AUDIT-2026-12-10.md`. Иконка оценена комитетом (3 члена,
  тай-брейкер qwen4-max).

## Известные ограничения (осознанные, не баги)

- Sony: WB/фокусное в NRT XML отсутствуют → в инспекторе секция «Съёмка» пустая (без выдумок).
- DJI Pocket 3 (без mp4 keys): WB/объектив лежат в per-frame djmd — не парсятся (бэклог).
- «Project» (наследование от проекта) не пишется API Resolve — Undo честно сообщает.
- Отдельного ICS для DJI D-Log M в Resolve нет (probe отклоняет пару) — пишется пресет
  `Rec.709 (Scene)` общим режимом (живая проба 2026-12-12 чинит загрязнённую IG);
  живой write-cycle приложением — повторная проба владельца.
- colr/CICP: H.264 (avcC) не парсится (только hvcC); HDR PQ — только skip (строка ICS
  не подтверждена живой записью).

## Текущий исследовательский цикл (с 2026-12-12): расширение модельного ряда

Задача: найти на NAS исходники камер, ещё не исследованных SteadyColor, но потенциально
поддерживаемых; зафиксировать список камер; узнать (только по открытым источникам, без
выдумок) способ извлечения Input Color Space / Input Gamma; сопоставить с возможностями
приложения; при достаточной доказательной базе — реализовать детекторы/маппинги с тестами.
Отчёт: `reports/CAMERA-EXPANSION-RESEARCH-2026-12-12.md`.

- NAS (только чтение, ничего не изменять/удалять): `/Volumes/Sources`
  (nfs 192.168.1.100:/mnt/Sources/Sources) и `/Volumes/Sources-1`
  (nfs 192.168.1.140:/share/CACHEDEV1_DATA/Sources) — уже смонтированы.
- База «что уже поддерживается»: `docs/version-matrix.md` §5.1, `src/steadycolor/detect/`,
  `src/steadycolor/mapping.py`; GUI-заготовки Canon/Fujifilm ждут образцов (T2).

## Исследовательский цикл расширения модельного ряда (завершён 2026-12-12)

Разведка обоих NAS (только чтение) + правки кода. Отчёт:
`reports/CAMERA-EXPANSION-RESEARCH-2026-12-12.md`; факты —
docs/version-matrix.md §5.2. Кратко:

- **Реализовано:** DJI-дроны с `djmd` (Mavic 3 Pro, O4P/Avata 2) — новая
  дрон-раскладка color-mode (`stream(2).unit(2).mode(3|4)`) + фикс ложного
  «D-Cinelike» на O4P (старый парсер читал посторонний varint по осмо-пути);
  Osmo 360 `.OSV`, Sony a7 IV, Lumix-«G7» (реально V-Log) — покрываются
  существующими детекторами/маппингами. Sony Cine4 (`ex-cine4`) — детект +
  честный skip с точной формулировкой (кривая не S-Log, примарисы
  S-Gamut3.Cine, подстановка S-Log3 — чужая кривая).
- **V2 (решение владельца 2026-12-12):** Panasonic GH5 Cinelike-D
  (`CINELIKE_D`/`BT.709`) — детект + **запись голого гамута `Rec.709`**
  (Cinelike D — плёночная кривая с приоритетом DR по мануалу GH5, гамут
  точный; строка подтверждена live write-probe §5.1; readback-нормализация —
  на живую контрольную пробу). Отчёт — addendum §8
  `reports/CAMERA-EXPANSION-RESEARCH-2026-12-12.md`.
- **Blocker:** Air 2/2S, Mavic Pro/2 Pro/3 (не Pro)/Mini 3 Pro, Insta360
  (X4/Go 3S) — цветовых метаданных в контейнере нет; iPhone Blackmagic Cam
  ProRes — гамма в контейнере не пишется. Canon/Fujifilm на NAS не найдены.
- Гейты: 115 тестов, ruff, mypy — зелёные. Живых записей в Resolve в цикле
  не выполнялось (все строки уже live-verified §5.1).

## Бэклог дальше (по приоритету, требует решений/образцов)

1. Живой write-cycle приложением пресета `Rec.709 (Scene)` для D-Log M на дроне
   (Mavic 3 Pro / Avata 2) в тестовом проекте Resolve; живой образец дрона с D-Log
   (enum 2) для подтверждения пары `DJI D-Gamut/D-Log` (сейчас — гипотеза по аналогии
   с Osmo; бывший гибрид `DJI D-Gamut` для D-Log M снят, см. V3).
2. Живая контрольная проба записи `Rec.709` (GH5 Cinelike-D, V2) —
   подтвердить readback-нормализацию голого гамута и снять оговорку §8.1
   отчёта.
3. Sony `S-Gamut3/S-Log3` и `S-Gamut/S-Log2` — end-to-end живые пробы записи.
4. DJI D-Log2 — живой файл-образец; colr/CICP HDR PQ — живой .mov
   (iPhone/BMD) для подтверждения записи.
5. iPhone Blackmagic Cam: живой импорт в Resolve — что Resolve ставит сам.
6. DJI Pocket 3: WB/объектив из djmd frame metadata.
7. Canon / Fujifilm — образцы (на исследованных NAS их нет); Sony Cine4 с
   примарисами BT.709 — живой образец для возможной пары (отчёт §8.2).
8. ~~Developer ID / нотаризация~~ — сделано 2027-01-01 (1.0.1: app + DMG подписаны и нотаризованы).
9. Windows-порт (последним, по §11).
10. i18n: перейти от строковых ключей к константам + CI-проверка полноты перевода.

## Как запускать (шпаргалка)

- GUI: открыть `tools/builds/v1.0.1/SteadyColor.app` (или `.dmg`) —
  Resolve должен быть запущен; сборка подписана Developer ID и нотаризована Apple.
- CLI: `PYTHONPATH=src .venv/bin/python -m steadycolor.cli scan|preview|apply|undo`.
- Гейты: `.venv/bin/python -m pytest -q && ruff check src tests tools && ruff format --check src tests && mypy src`.
- Сборка новой версии: поднять версию в `src/steadycolor/app/version.py` (+`pyproject.toml`,
  бейдж README; `steadycolor/__init__.py` читает версию из `app.version`) →
  `.venv/bin/python tools/build_app.py` → `.venv/bin/python tools/build_dmg.py` →
  `tools/builds/v<версия>/`.
