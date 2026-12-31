"""The preview and description shown below a list of themes."""

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from dashb.metric_report import reason_text

PREVIEW_WIDTH = 200


def missing_text(missing: dict[str, str]) -> str:
    by_reason: dict[str, list[str]] = {}
    for name, reason in missing.items():
        by_reason.setdefault(reason, []).append(name)
    return "\n".join(
        f"- {', '.join(names)}: {reason_text(reason)}" for reason, names in by_reason.items()
    )


class ThemeDetails(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.preview = QLabel(self)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.text = QLabel(self)
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setOpenExternalLinks(True)
        self.text.setMinimumHeight(140)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self.preview)
        layout.addWidget(self.text, 1)
        self.clear()

    def clear(self) -> None:
        self.text.clear()
        self.set_preview(QPixmap())

    def set_theme(self, name: str, id: str, author: str, paragraphs: list[str], link="") -> None:
        # Escaped, because theme text isn't ours and the label renders HTML.
        title = f"<b>{escape(name)}</b> ({escape(id)})"
        if author:
            title += f" by {escape(author)}"
        parts = [escape(part).replace("\n", "<br>") for part in paragraphs if part]
        if link:
            parts.insert(0, f'<a href="{escape(link)}">{escape(link)}</a>')
        self.text.setText("<br><br>".join([title, *parts]))

    def set_preview(self, pixmap: QPixmap) -> None:
        self.preview.setVisible(not pixmap.isNull())
        if not pixmap.isNull():
            self.preview.setPixmap(
                pixmap.scaled(
                    PREVIEW_WIDTH,
                    PREVIEW_WIDTH,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
