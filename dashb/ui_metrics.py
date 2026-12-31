"""Window listing every metric and whether this PC has it."""

from typing import Optional

from PySide6.QtWidgets import (
    QDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from dashb.metric_report import MetricReport, reason_text


class MetricsWindow(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Metrics")
        self.resize(640, 480)

        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        self.filter_input = QLineEdit(self)
        self.filter_input.setPlaceholderText("Filter")
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.textChanged.connect(self._apply_filter)

        self.table = QTreeWidget(self)
        self.table.setHeaderLabels(["Metric", "Unit", "On this PC"])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)

        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addWidget(self.filter_input)
        layout.addWidget(self.table)
        self.set_report(None)

    def set_report(self, report: Optional[MetricReport]) -> None:
        self.table.clear()
        if report is None:
            self.summary.setText("Start the server to see what this PC can measure.")
            return
        self.summary.setText(
            f"{len(report.available)} available, {len(report.unavailable)} not. "
            "A metric is only read while a dashboard shows it."
        )
        rows = [(name, unit, "Available") for name, unit in report.available.items()]
        rows += [(name, "", reason_text(why)) for name, why in report.unavailable.items()]
        for row in sorted(rows):
            item = QTreeWidgetItem(self.table, row)
            item.setToolTip(2, row[2])
            if row[0] in report.unavailable:
                for column in range(3):
                    item.setForeground(column, self.palette().placeholderText())
        self._apply_filter()

    def _apply_filter(self) -> None:
        text = self.filter_input.text().strip().lower()
        for index in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(index)
            item.setHidden(text not in item.text(0).lower())
