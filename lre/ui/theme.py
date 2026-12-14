"""Tema scuro minimale con font monospace."""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QMenu

BG = "#0b0b0c"
PANEL = "#141416"
PANEL2 = "#1b1b1e"
BORDER = "#2a2a2e"
TEXT = "#d8d8d8"
DIM = "#76767c"
ACCENT = "#f2f2f2"
OK = "#5fd38d"
WARN = "#f0b43c"
CLIP = "#ff4d4d"
SEL = "#34343a"
PHASE = "#7aa7ff"           # polarita' invertita (Ø)

MONO_FAMILIES = ["JetBrains Mono", "Cascadia Mono", "Consolas", "SF Mono", "Menlo",
                 "DejaVu Sans Mono", "Liberation Mono", "Courier New",
                 # caratteri cinesi/giapponesi/cirillici non presenti nei font monospace occidentali
                 "Microsoft YaHei UI", "Yu Gothic UI", "Meiryo", "Noto Sans CJK SC", "Noto Sans Mono CJK SC",
                 "Noto Serif CJK SC", "monospace"]


def mono_font(size: float = 9.0, bold: bool = False) -> QFont:
    available = set(QFontDatabase.families())
    fams = [f for f in MONO_FAMILIES if f in available] or ["monospace"]
    f = QFont()
    f.setFamilies(fams)
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


class _PopupFontFixer(QObject):
    """Su Windows gli elenchi a tendina e i menu ignorano il font dell'applicazione: quando si aprono
    gli assegniamo il font monospace, anche voce per voce (FontRole), che nessuno stile puo' scavalcare."""

    def __init__(self, font: QFont):
        super().__init__()
        self.font = font

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.Show, QEvent.Type.Polish):
            try:
                if isinstance(obj, QComboBox):
                    self._fix_combo(obj)
                elif isinstance(obj, QAbstractItemView):        # elenco a tendina appena aperto
                    w = obj.parentWidget()
                    while w is not None and not isinstance(w, QComboBox):
                        w = w.parentWidget()
                    if w is not None:
                        self._fix_combo(w)
                elif isinstance(obj, QMenu):
                    if obj.font().family() != self.font.family():
                        obj.setFont(self.font)
            except RuntimeError:
                pass
        return False

    def _fix_combo(self, cb: QComboBox):
        f = QFont(self.font)
        f.setPointSizeF(cb.font().pointSizeF() if cb.font().pointSizeF() > 0 else self.font.pointSizeF())
        view: QAbstractItemView = cb.view()
        view.setFont(f)
        model = cb.model()
        for r in range(model.rowCount()):
            idx = model.index(r, cb.modelColumn())
            if model.data(idx, Qt.ItemDataRole.FontRole) is None:
                model.setData(idx, f, Qt.ItemDataRole.FontRole)


_fixer = None


def apply(app):
    app.setStyle("Fusion")
    f = mono_font(9)
    app.setFont(f)
    # Windows assegna font di sistema propri a menu, elenchi a tendina e tooltip: li riallineiamo
    for cls in ("QMenu", "QMenuBar", "QComboBox", "QComboBoxListView", "QAbstractItemView", "QListView",
                "QTreeView", "QToolTip", "QTipLabel", "QMessageBox", "QHeaderView", "QPlainTextEdit"):
        app.setFont(f, cls)
    from PySide6.QtWidgets import QToolTip
    QToolTip.setFont(f)                     # anche i suggerimenti (su Windows usano il font di sistema)
    global _fixer
    _fixer = _PopupFontFixer(f)
    app.installEventFilter(_fixer)
    pal = QPalette()
    for role, col in [
        (QPalette.ColorRole.Window, BG), (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, PANEL), (QPalette.ColorRole.AlternateBase, PANEL2),
        (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.Button, PANEL2),
        (QPalette.ColorRole.ButtonText, TEXT), (QPalette.ColorRole.Highlight, SEL),
        (QPalette.ColorRole.HighlightedText, ACCENT), (QPalette.ColorRole.ToolTipBase, PANEL2),
        (QPalette.ColorRole.ToolTipText, TEXT), (QPalette.ColorRole.PlaceholderText, DIM),
    ]:
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(QSS)


QSS = f"""
* {{ color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
QLabel#title {{ color: {ACCENT}; font-weight: bold; letter-spacing: 2px; }}
QLabel.dim, QLabel[dim="true"] {{ color: {DIM}; }}
QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 4px; }}
QFrame#header {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}
QGroupBox {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 4px; margin-top: 14px; padding: 8px 6px 6px 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {DIM}; letter-spacing: 1px; }}
QPushButton {{ background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 3px; padding: 5px 10px; }}
QPushButton:hover {{ border-color: {DIM}; color: {ACCENT}; }}
QPushButton:pressed {{ background: {SEL}; }}
QPushButton:disabled {{ color: #46464b; border-color: #1f1f22; }}
QPushButton:checked {{ background: {ACCENT}; color: {BG}; border-color: {ACCENT}; }}
QPushButton#primary {{ border-color: {DIM}; }}
QPushButton#mute:checked {{ background: {WARN}; border-color: {WARN}; color: {BG}; }}
QPushButton#solo:checked {{ background: {OK}; border-color: {OK}; color: {BG}; }}
QPushButton#polarity:checked {{ background: {PHASE}; border-color: {PHASE}; color: {BG}; }}
QComboBox, QLineEdit, QDoubleSpinBox, QSpinBox {{ background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 3px; padding: 3px 6px; selection-background-color: {SEL}; }}
QComboBox:hover, QLineEdit:focus, QDoubleSpinBox:focus {{ border-color: {DIM}; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {DIM}; border-radius: 3px; padding: 4px; outline: 0; color: {TEXT}; }}
QComboBox QAbstractItemView::item {{ min-height: 22px; padding: 2px 8px; border: 1px solid transparent; border-radius: 3px; }}
QComboBox QAbstractItemView::item:selected, QComboBox QAbstractItemView::item:hover {{ background: {PANEL2}; border: 1px solid {DIM}; color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 14px; }}
QCheckBox::indicator {{ width: 12px; height: 12px; border: 1px solid {DIM}; border-radius: 2px; background: {PANEL2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QScrollArea {{ background: {BG}; border: none; }}
QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QScrollBar:horizontal {{ background: {BG}; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; min-width: 30px; }}
QScrollBar:vertical {{ background: {BG}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QSlider::groove:vertical {{ background: #050506; border: 1px solid {BORDER}; width: 4px; border-radius: 2px; }}
QSlider::handle:vertical {{ background: {ACCENT}; height: 20px; margin: 0 -9px; border-radius: 3px; }}
QSlider::groove:horizontal {{ background: #050506; border: 1px solid {BORDER}; height: 4px; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 10px; margin: -6px 0; border-radius: 2px; }}
QSlider::handle:disabled {{ background: #3a3a3e; }}
QProgressBar {{ background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 3px; text-align: center; color: {ACCENT}; min-height: 16px; font-weight: bold; }}
QProgressBar::chunk {{ background: #4a4a52; border-radius: 2px; }}
QStatusBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; color: {DIM}; }}
QMessageBox {{ background: {BG}; }}
QMenu {{ background: {PANEL}; border: 1px solid {DIM}; border-radius: 3px; padding: 4px; color: {TEXT}; }}
QMenu::item {{ background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 5px 28px 5px 10px; margin: 1px 0; }}
QMenu::item:selected {{ background: {PANEL2}; border: 1px solid {DIM}; color: {ACCENT}; }}
QMenu::item:disabled {{ color: #46464b; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 4px; }}
QMenu::right-arrow {{ width: 8px; height: 8px; }}
QPushButton::menu-indicator {{ width: 0; image: none; }}
"""
