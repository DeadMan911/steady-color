"""SteadyColor main window: source, media-pool check, destination.

The layout follows SteadyTakes 3.0.0 (:mod:`steadycolor.app.steady_ui`).  All Resolve work happens in a
worker thread; the window never touches the pool directly except through
:mod:`steadycolor.app.service`.
"""

from __future__ import annotations

from collections.abc import Callable
from threading import Event
from typing import cast

from PySide6.QtCore import QEvent, QModelIndex, QRectF, QSettings, Qt
from PySide6.QtGui import QCloseEvent, QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..cli import LedgerStore, default_ledger_dir
from ..compat import check_environment
from ..detect.registry import FAMILIES, FamilyInfo, FamilyStatus
from ..plan import ALREADY_CORRECT, ALREADY_SET, AutocolorRow
from ..pool_write import PROJECT_ICS, ExecutionReport, PoolSession
from . import about as about_mod
from . import icons, service
from . import steady_ui as ui
from .donate import DonateDialog
from .i18n import LANGUAGES, files_word, set_language, t, t_en
from .inspector import MetadataInspector, pretty_token
from .integrity import integrity_status
from .settings import GuiSettings
from .theme import ACCENT, SUCCESS, TEXT, TEXT_FAINT, TEXT_MUTED, paint_window
from .workers import FunctionWorker

__all__ = ["MainWindow"]

TABLE_HEADERS = ("Файл", "Сейчас в проекте", "Записано камерой", "Что изменится")

_FAMILY_HINTS = {
    "bmd": "Resolve настраивает BRAW сам",
    "colr": "Цветовые метки внутри файла",
}


def _family_hint(family_id: str, info: FamilyInfo) -> str:
    if info.status is FamilyStatus.READY:
        return t(_FAMILY_HINTS.get(family_id, ""))
    return t("Доступен после подтверждения на реальном файле.")


def _row_counts(rows: list[AutocolorRow]) -> tuple[int, int, int]:
    planned = sum(1 for row in rows if row.planned)
    already = sum(1 for row in rows if row.skip_reason in (ALREADY_SET, ALREADY_CORRECT))
    return planned, already, len(rows) - planned - already


def _row_summary(rows: list[AutocolorRow]) -> str:
    planned, already, skipped = _row_counts(rows)
    word = files_word(len(rows))
    return (
        f"{len(rows)} {word}: {planned} {t('к записи')} · {already} "
        f"{t('без изменений')} · {skipped} {t('пропуск')}"
    )


_DONATE_HOLDER: list[DonateDialog] = []  # keeps non-modal donate dialogs alive after close


def _application() -> QApplication | None:
    """The running QApplication with widget-level typing (D33)."""
    instance = QApplication.instance()
    return cast("QApplication", instance) if instance is not None else None


class MainWindow(QWidget):
    """One-page window; ``run_async=False`` executes jobs inline (tests)."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], PoolSession] | None = None,
        ledger: LedgerStore | None = None,
        settings: GuiSettings | None = None,
        settings_store: QSettings | None = None,
        run_async: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session_factory = session_factory or PoolSession.connect
        self._ledger = ledger or LedgerStore(default_ledger_dir())
        self._settings_store = settings_store
        self._settings = settings or GuiSettings.load(settings_store)
        self._run_async = run_async
        self._session: PoolSession | None = None
        self._rows: list[AutocolorRow] = []
        self._worker: FunctionWorker | None = None
        self._cancel_event: Event | None = None
        self._donate_asked = False
        self._donate_dialog: DonateDialog | None = None
        # D33: intercept Cmd+Q / Quit so the donation offer can appear before
        # the app actually exits (a plain closeEvent never fires there).
        app_instance = QApplication.instance()
        if app_instance is not None:
            app_instance.installEventFilter(self)
        self._inspector: MetadataInspector | None = None
        self._busy = False
        self._stale = False
        self._compat_warnings = check_environment()
        self._integrity_ok, self._integrity_note = integrity_status()
        set_language(self._settings.language)

        self._build_ui()
        self._apply_settings()
        self._connect_signals()
        self._apply_texts()
        self._update_controls()
        if self._integrity_ok:
            self._set_status(self._idle_status())
        else:
            self._set_status(t("ВНИМАНИЕ: подпись приложения нарушена — запись заблокирована."))

    # ---- construction ----------------------------------------------------
    def _build_ui(self) -> None:
        self.setWindowTitle("SteadyColor for Resolve")
        self.setMinimumSize(1040, 620)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_source())
        root.addWidget(self._build_center(), 1)
        root.addWidget(self._build_destination())
        self._start.button.setFocus()

    def _build_source(self) -> ui.Sidebar:
        side = ui.Sidebar()
        layout = side.body
        self._source_title = ui.label("", "cardTitle")
        layout.addWidget(self._source_title)
        self._scan_button = QPushButton()
        self._scan_button.setObjectName("scanButton")
        self._scan_button.setMinimumHeight(40)
        layout.addWidget(self._scan_button)
        layout.addSpacing(8)

        self._families_toggle = ui.nav_button("", "next", "familiesToggle")
        self._families_toggle.setCheckable(True)
        layout.addWidget(self._families_toggle)
        self._families_panel = QWidget()
        self._families_panel.setProperty("clear", True)
        families = QVBoxLayout(self._families_panel)
        families.setContentsMargins(14, 0, 0, 0)
        families.setSpacing(2)
        self._family_boxes: dict[str, QCheckBox] = {}
        for family_id, info in FAMILIES.items():
            box = QCheckBox(info.label)
            box.setObjectName(f"family_{family_id}")
            families.addWidget(box)
            self._family_boxes[family_id] = box
        self._families_panel.hide()
        layout.addWidget(self._families_panel)
        layout.addStretch(1)

        divider = QFrame()
        divider.setObjectName("divider")
        layout.addWidget(divider)
        self._language = QComboBox()
        self._language.setObjectName("languageCombo")
        self._language_codes = [code for code, _name in LANGUAGES]
        for _code, name in LANGUAGES:
            self._language.addItem(t(name))
        if self._settings.language in self._language_codes:
            self._language.setCurrentIndex(self._language_codes.index(self._settings.language))
        layout.addWidget(self._language)
        self._about_button = ui.nav_button("", "help", "aboutButton")
        self._about_button.clicked.connect(lambda: about_mod.show_about(self))
        layout.addWidget(self._about_button)
        return side

    def _build_center(self) -> QWidget:
        center = QWidget()
        center.setObjectName("centerColumn")
        layout = QVBoxLayout(center)
        layout.setContentsMargins(20, 14, 20, 10)
        layout.setSpacing(12)

        header = QHBoxLayout()
        names = QVBoxLayout()
        names.setSpacing(0)
        self._project_label = ui.label("SteadyColor", "title")
        self._chip = ui.label("Resolve не подключён", "meta")
        names.addWidget(self._project_label)
        names.addWidget(self._chip)
        header.addLayout(names)
        header.addStretch(1)
        self._stepper = ui.Stepper()
        header.addWidget(self._stepper)
        layout.addLayout(header)

        self._stack = QStackedWidget()
        self._stack.setProperty("clear", True)
        self._start = ui.StartPanel("preset")
        self._stack.addWidget(self._start)

        result = QWidget()
        result.setProperty("clear", True)
        box = QVBoxLayout(result)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        summary = QFrame()
        summary.setObjectName("card")
        row = QHBoxLayout(summary)
        row.setContentsMargins(20, 12, 20, 14)
        row.setSpacing(44)
        self._metrics = (ui.Metric(ACCENT, soft=False), ui.Metric(SUCCESS), ui.Metric(TEXT_FAINT))
        for metric in self._metrics:
            row.addWidget(metric)
        row.addStretch(1)
        box.addWidget(summary)
        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(8, 6, 8, 8)
        inner.addWidget(self._build_table())
        box.addWidget(card, 1)
        self._stack.addWidget(result)
        layout.addWidget(self._stack, 1)

        self._status = ui.label("", "statusText", wrap=True)
        layout.addWidget(self._status)
        return center

    def _build_table(self) -> QTableWidget:
        table = QTableWidget(0, len(TABLE_HEADERS))
        table.setObjectName("previewTable")
        table.setHorizontalHeaderLabels(list(TABLE_HEADERS))
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(36)
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        header = table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        # Long names and reasons are elided here and shown in full in the tooltip.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 164), (3, 172)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            table.setColumnWidth(column, width)
        self._table = table
        return table

    def _build_destination(self) -> ui.Sidebar:
        side = ui.Sidebar(right=True)
        layout = side.body
        self._destination_title = ui.label("", "cardTitle")
        layout.addWidget(self._destination_title)
        self._apply_button = QPushButton()
        self._apply_button.setObjectName("applyButton")
        self._apply_button.setMinimumHeight(40)
        layout.addWidget(self._apply_button)
        layout.addSpacing(8)
        self._mode_title = ui.label("", "sectionHeader")
        layout.addWidget(self._mode_title)
        self._mode_report = QRadioButton()
        self._mode_report.setObjectName("modeReport")
        self._mode_write = QRadioButton()
        self._mode_write.setObjectName("modeWrite")
        layout.addWidget(self._mode_report)
        layout.addWidget(self._mode_write)
        self._only_empty = QCheckBox()
        self._only_empty.setObjectName("onlyEmpty")
        layout.addWidget(self._only_empty)
        self._mode_note = ui.label("", "meta", wrap=True)
        layout.addWidget(self._mode_note)
        layout.addSpacing(8)
        self._undo_button = ui.nav_button("", "reset", "undoButton")
        layout.addWidget(self._undo_button)
        layout.addStretch(1)
        self._safety_note = ui.label("", "meta", wrap=True)
        layout.addWidget(self._safety_note)
        return side

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802, ARG002 - Qt API
        painter = QPainter(self)
        paint_window(painter, QRectF(self.rect()))
        painter.end()

    # ---- settings --------------------------------------------------------
    def _apply_settings(self) -> None:
        self._mode_write.setChecked(self._writes_enabled())
        self._mode_report.setChecked(not self._writes_enabled())
        self._only_empty.setChecked(self._settings.only_empty)
        for family_id, box in self._family_boxes.items():
            box.setChecked(self._settings.families.get(family_id, False))

    def _connect_signals(self) -> None:
        self._mode_write.toggled.connect(self._on_toggle)
        self._only_empty.toggled.connect(self._on_only_empty)
        self._families_toggle.toggled.connect(self._on_families_toggled)
        self._start.button.clicked.connect(self._on_scan)
        for box in self._family_boxes.values():
            box.toggled.connect(self._on_family_changed)
        self._table.currentCellChanged.connect(self._on_row_selected)
        self._scan_button.clicked.connect(self._on_scan)
        self._apply_button.clicked.connect(self._on_apply)
        self._undo_button.clicked.connect(self._on_undo)
        self._language.currentIndexChanged.connect(self._on_language_changed)

    def _on_language_changed(self) -> None:
        index = self._language.currentIndex()
        codes = getattr(self, "_language_codes", ["system", "ru", "en"])
        lang = codes[index] if 0 <= index < len(codes) else "system"
        if lang == self._settings.language:
            return
        self._settings.language = lang
        self._settings.save(self._settings_store)
        set_language(lang)
        self._apply_texts()

    def _apply_texts(self) -> None:
        """Retranslate every static text for the active language."""
        self._source_title.setText(t("ИСТОЧНИК"))
        self._destination_title.setText(t("НАЗНАЧЕНИЕ"))
        self._start.title.setText(t("Правильный цвет для каждой камеры"))
        self._start.text.setText(
            t("SteadyColor прочитает профиль из самих файлов\nи подготовит медиапул Resolve.")
        )
        self._start.note.setText(t("Проверка ничего не меняет в проекте."))
        self._start.button.setText(t("Проверить медиапул"))
        self._mode_title.setText(t("Что делать с профилями"))
        self._mode_report.setText(t("Только проверить"))
        self._mode_write.setText(t("Записывать в проект"))
        self._only_empty.setText(t("Заполнять только пустые"))
        self._only_empty.setToolTip(t("Выкл.: неверные исправляются по метаданным (Rec.709 → ICS камеры)."))
        self._safety_note.setText(t("Видеофайлы не изменяются. Запись можно отменить."))
        self._about_button.setText(t("О программе"))
        self._stepper.set_titles(t("Медиапул"), t("Проверка"), t("Запись"))
        self._metrics[1].caption.setText(t("уже верно"))
        self._metrics[2].caption.setText(t("без изменений"))
        self._language.setToolTip(t("Язык интерфейса"))
        for i, (_code, name) in enumerate(LANGUAGES):
            self._language.setItemText(i, t(name))
        self._table.setHorizontalHeaderLabels([t(h) for h in TABLE_HEADERS])
        self._apply_button.setText(t("Записать в Resolve"))
        self._undo_button.setText(t("Отменить запись"))
        for family_id, box in self._family_boxes.items():
            box.setText(t(FAMILIES[family_id].label))
            box.setToolTip(_family_hint(family_id, FAMILIES[family_id]))
        for state in ("Resolve не подключён", "Resolve подключён", "режим не RCM v2"):
            if self._chip.text() in (state, t(state)) or self._chip.text() == t_en(state):
                self._chip.setText(t(state))
                break
        if self._rows:
            self._fill_table(self._rows)  # re-render existing rows in the new language
        self._set_status(self._idle_status())
        self._update_controls()

    def _on_row_selected(self, row_index: int, _col: int, _prev_row: int, _prev_col: int) -> None:
        if row_index < 0 or row_index >= len(self._rows):
            return
        row = self._rows[row_index]
        if self._inspector is None:
            self._inspector = MetadataInspector(self)  # one reusable panel
        session = self._session
        clip = session.clips.get(row.clip) if session else None
        path = ""
        if clip is not None:
            try:
                path = str(clip.get_property("File Path") or "")
            except Exception:  # noqa: BLE001 - mock/absent properties
                path = ""
        self._inspector.show_row(row, clip, path)
        item = self._table.item(row_index, 0)
        rect = self._table.visualItemRect(item) if item is not None else self._table.visualRect(QModelIndex())
        row_global_y = self._table.viewport().mapToGlobal(rect.topLeft()).y()
        self._inspector.show()
        self._inspector.adjustSize()
        self._inspector.position_near(self, row_global_y)
        self._inspector.raise_()

    def _writes_enabled(self) -> bool:
        return self._settings.apply_enabled and not self._settings.dry_run

    def _on_toggle(self) -> None:
        self._persist_settings()
        self._set_status(self._idle_status() if not self._rows else self._status.text())
        self._update_controls()

    def _on_only_empty(self) -> None:
        self._on_toggle()
        self._plan_outdated()

    def _on_family_changed(self) -> None:
        self._on_toggle()
        self._plan_outdated()

    def _plan_outdated(self) -> None:
        """The rows were planned with other options: check again before writing."""
        if self._rows:
            self._stale = True
            self._set_status(t("Параметры изменены. Проверьте медиапул ещё раз."))
            self._update_controls()

    def _on_families_toggled(self, opened: bool) -> None:
        self._families_panel.setVisible(opened)
        icons.set_icon(self._families_toggle, "down" if opened else "next", TEXT_MUTED, 16)

    def _persist_settings(self) -> None:
        self._settings.apply_enabled = self._mode_write.isChecked()
        self._settings.dry_run = not self._mode_write.isChecked()
        self._settings.only_empty = self._only_empty.isChecked()
        for family_id, box in self._family_boxes.items():
            ready = FAMILIES[family_id].status is FamilyStatus.READY
            self._settings.families[family_id] = ready and box.isChecked()
        self._settings.save(self._settings_store)

    # ---- actions ---------------------------------------------------------
    def _on_scan(self) -> None:
        only_empty = self._settings.only_empty
        families = self._settings.enabled_families()
        self._set_busy(True, t("Сканирование…"))

        def job() -> tuple[PoolSession, list[AutocolorRow]]:
            # Always reconnect: the operator may have switched projects in
            # Resolve since the last scan; a cached session would show stale
            # clips and "no file path" rows.
            session = self._session_factory()
            return session, service.scan_pool(
                session, only_empty=only_empty, enabled_families=families, cancel_event=self._cancel_event
            )

        self._start_worker(job, self._scan_done, self._worker_failed)

    def _on_apply(self) -> None:
        if not self._writes_enabled() or not self._has_plan():
            return
        apply = True
        only_empty = self._settings.only_empty
        families = self._settings.enabled_families()
        self._set_busy(True, t("Запись…"))

        def job() -> tuple[PoolSession, ExecutionReport, list[AutocolorRow]]:
            session = self._session_factory()  # fresh: project may have changed
            report, _planned = service.write_pool(
                session,
                only_empty=only_empty,
                enabled_families=families,
                apply=apply,
                cancel_event=self._cancel_event,
            )
            if apply and report.has_writes:
                self._ledger.save(report.ledger_dicts())
            rows = service.scan_pool(
                session, only_empty=only_empty, enabled_families=families, cancel_event=self._cancel_event
            )
            return session, report, rows

        self._start_worker(job, self._apply_done, self._worker_failed)

    def _on_undo(self) -> None:
        try:
            ledger_rows = self._ledger.load()
        except (OSError, ValueError, AttributeError) as exc:
            self._set_status(t("Журнал записей повреждён: {error}").format(error=exc))
            return
        if not ledger_rows:
            self._set_status(t("Журнал пуст — откатывать нечего"))
            return
        only_empty = self._settings.only_empty
        families = self._settings.enabled_families()
        self._set_busy(True, t("Откат по журналу…"))

        def job() -> tuple[PoolSession, ExecutionReport, list[AutocolorRow]]:
            from ..pool_write import revert_ledger

            session = self._session_factory()  # fresh: project may have changed
            report = revert_ledger(session, ledger_rows, cancel_event=self._cancel_event)
            # Consume the reverted batch (undo = last application, repeatedly)
            # unless the revert was cancelled mid-way (retryable).
            if not any("прерван" in error for error in report.errors):
                self._ledger.pop_last_batch()
            rows = service.scan_pool(
                session, only_empty=only_empty, enabled_families=families, cancel_event=self._cancel_event
            )
            return session, report, rows

        self._start_worker(job, self._apply_done, self._worker_failed)

    # ---- worker plumbing --------------------------------------------------
    def _start_worker(self, job, on_done, on_error) -> None:
        self._cancel_event = Event()
        if not self._run_async:
            try:
                result = job()
            except Exception as exc:  # noqa: BLE001
                self._finish(on_error, str(exc))
            else:
                self._finish(on_done, result)
            return

        worker = FunctionWorker(job, self)
        self._worker = worker
        worker.done.connect(lambda result: self._finish(on_done, result))
        worker.failed.connect(lambda message: self._finish(on_error, message))
        worker.finished.connect(self._worker_finished)
        worker.start()

    def _stop_worker(self) -> None:
        """Cooperatively cancel the running job and wait for it to finish.

        Destroying a window whose QThread (parented to it) still runs aborts
        the process ("QThread: Destroyed while thread is still running");
        jobs check the cancel event between clips/ops, so wait() returns as
        soon as the current file/Resolve call completes.
        """
        worker = self._worker
        if worker is None or not worker.isRunning():
            return
        if self._cancel_event is not None:
            self._cancel_event.set()
        worker.requestInterruption()
        worker.wait()

    def _finish(self, callback, payload) -> None:
        self._set_busy(False)
        callback(payload)

    def _worker_finished(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()

    def _worker_failed(self, message: str) -> None:
        self._set_status(t("Ошибка: {message}").format(message=t(message)))

    # ---- results ----------------------------------------------------------
    def _scan_done(self, result: tuple[PoolSession, list[AutocolorRow]]) -> None:
        session, rows = result
        self._session = session
        self._rows = rows
        self._stale = False
        self._fill_table(rows)
        self._update_context(session)
        self._set_status(t("Проверка завершена. Проект не изменён."))
        self._update_controls()

    def _apply_done(self, result: tuple[PoolSession, ExecutionReport, list[AutocolorRow]]) -> None:
        session, report, rows = result
        self._session = session
        self._rows = rows
        self._stale = False
        self._fill_table(rows)
        self._update_context(session)
        if report.guard_error:
            self._set_status(f"GUARD: {t(report.guard_error)}")
        elif report.errors:
            self._set_status(f"{t(report.summary())} · {t(report.errors[0])}")
        else:
            note = ""
            if any(row.before == PROJECT_ICS for row in report.ledger):
                note = t(" · откат не вернёт «Project» (Resolve его не пишет)")
            self._set_status(f"{t(report.summary())} · {_row_summary(rows)}{note}")
        self._update_controls()

    # ---- rendering --------------------------------------------------------
    def _fill_table(self, rows: list[AutocolorRow]) -> None:
        self._table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            profile = " / ".join(
                x for x in (pretty_token(row.detected_gamma), pretty_token(row.detected_primaries)) if x
            )
            detect = " · ".join(x for x in (row.vendor, profile) if x) or "—"
            cells = (row.clip, row.current or t("(пусто)"), detect, t(row.planned or row.skip_reason or "—"))
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setToolTip(t(text))
                if column == 3 and row.planned:
                    item.setForeground(QColor(ACCENT))
                elif column == 0:
                    item.setForeground(QColor(TEXT))
                elif column == 1 and not row.current:
                    item.setForeground(QColor(TEXT_FAINT))
                else:
                    item.setForeground(QColor(TEXT_MUTED))
                self._table.setItem(index, column, item)
        self._stack.setCurrentIndex(1 if rows else 0)
        self._rows = rows
        for metric, value in zip(self._metrics, _row_counts(rows), strict=True):
            metric.value.setText(str(value))
        self._metrics[0].caption.setText(t("нужно записать"))

    def _update_context(self, session: PoolSession) -> None:
        project = session.project
        name_getter = getattr(project, "GetName", None)
        project_name = ""
        if callable(name_getter):
            try:
                project_name = str(name_getter() or "")
            except Exception:  # noqa: BLE001 - mock/absent project
                project_name = ""
        self._project_label.setText(project_name or t("Медиапул"))

        chip = t("Resolve подключён")
        try:
            settings = project.GetSettings() if project is not None else {}
            guard_ok = (
                str(settings.get("colorScienceMode", "")) == "davinciYRGBColorManagedv2"
                and str(settings.get("isAutoColorManage", "0")) == "0"
            )
            chip = t("Resolve подключён") if guard_ok else t("режим не RCM v2")
        except Exception:  # noqa: BLE001 - mock project without GetSettings
            pass
        self._chip.setText(chip)

    def _idle_status(self) -> str:
        if not self._integrity_ok:
            note = f" ({self._integrity_note})" if self._integrity_note else ""
            return t("ВНИМАНИЕ: подпись приложения нарушена — запись заблокирована.") + note
        if self._writes_enabled():
            return t("Готово. Запись в проект включена, её можно отменить.")
        return t("Готово. Проверка ничего не меняет в проекте.")

    def _set_status(self, text: str) -> None:
        tooltip = "\n".join(t(warning) for warning in self._compat_warnings)
        self._status.setText(text)
        self._status.setToolTip(tooltip)
        self._chip.setToolTip(tooltip)

    def _set_busy(self, busy: bool, text: str | None = None) -> None:
        self._busy = busy
        if text is not None:
            self._set_status(text)
        self._update_controls()

    def _update_controls(self) -> None:
        busy = self._busy
        write = self._writes_enabled()
        planned = self._has_plan() and not self._stale
        self._mode_report.setEnabled(not busy)
        self._mode_write.setEnabled(not busy and self._integrity_ok)
        self._only_empty.setEnabled(not busy)
        self._language.setEnabled(not busy)
        for family_id, box in self._family_boxes.items():
            box.setEnabled(FAMILIES[family_id].status is FamilyStatus.READY and not busy)
        enabled = len(self._settings.enabled_families())
        ready = sum(1 for info in FAMILIES.values() if info.status is FamilyStatus.READY)
        count = t("все") if enabled == ready else f"{enabled} / {ready}"
        self._families_toggle.setText(f"{t('Камеры')} · {count}")

        self._scan_button.setEnabled(not busy)
        self._scan_button.setText(t("Проверить ещё раз") if self._rows else t("Проверить медиапул"))
        self._start.button.setEnabled(not busy)
        self._apply_button.setEnabled(write and planned and not busy and self._integrity_ok)
        self._undo_button.setEnabled(not busy and self._ledger_has_rows() and self._integrity_ok)
        self._mode_note.setText(
            t("Чтобы записать найденное, выберите «Записывать в проект».") if planned and not write else ""
        )
        on_start = self._stack.currentIndex() == 0
        ui.set_accent(self._start.button, True, "preset")
        ui.set_accent(self._scan_button, not on_start and self._stale, "reset" if self._rows else "preset")
        ui.set_accent(self._apply_button, write and planned, "to_resolve")
        if not self._rows:
            states = (
                (ui.DONE, ui.ACTIVE, ui.PENDING) if self._session else (ui.ACTIVE, ui.PENDING, ui.PENDING)
            )
        elif self._stale:
            states = (ui.DONE, ui.ACTIVE, ui.PENDING)
        else:
            states = (ui.DONE, ui.DONE, ui.ACTIVE if planned else ui.DONE)
        self._stepper.set_states(*states)

    def _has_plan(self) -> bool:
        return any(row.planned for row in self._rows)

    def _ledger_has_rows(self) -> bool:
        try:
            return bool(self._ledger.load())
        except Exception:  # noqa: BLE001 - unreadable ledger is "nothing to undo"
            return False

    # ---- donation offer on exit (D21 port, hardened like SteadyCard D33) --

    def _should_offer_donate(self) -> bool:
        return not self._settings.donate_thanked and not self._donate_asked

    def _offer_donate(self) -> None:
        """Show the non-modal offer (no parent: survives the main window).

        In the real app (main() sets quitOnLastWindowClosed(False)) the app
        quits only when the offer itself is closed — otherwise closing the
        main window on Cmd+Q kills the offer before it can be read.
        """
        self._donate_asked = True

        def _mark_donated() -> None:
            self._settings.donate_thanked = True
            self._settings.save(self._settings_store)

        dialog = DonateDialog(on_already=_mark_donated)
        app = _application()
        if app is not None and not app.quitOnLastWindowClosed():
            dialog.finished.connect(app.quit)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        _DONATE_HOLDER.append(dialog)
        self._donate_dialog = dialog

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: ARG002 - Qt signature
        # Cmd+Q / app quit never delivers a window closeEvent first — swallow
        # the first Quit, show the offer, and let its «finished» quit for real.
        if event.type() == QEvent.Type.Quit:
            if self._worker is not None and self._worker.isRunning():
                self._stop_worker()
            if self._should_offer_donate():
                self._offer_donate()
                return True
        return super().eventFilter(watched, event)

    # ---- Qt ---------------------------------------------------------------
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        self._stop_worker()
        offered = self._should_offer_donate()
        if offered:
            self._offer_donate()
        super().closeEvent(event)
        app = _application()
        if not offered and app is not None and not app.quitOnLastWindowClosed():
            app.quit()
