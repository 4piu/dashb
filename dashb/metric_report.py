"""What this PC can measure, as told by the server process to the desktop app.

Only the server may read sensors: a second process doing so would raise a second UAC
prompt. It prints one line of JSON to stdout when it starts; its log goes to stderr.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

# Set by the app to ask the server for the report.
REPORT_ENV = "DASHB_REPORT_METRICS"
_MARKER = "dashb-metrics"

UNKNOWN = "unknown"
REASON_TEXT = {
    "no_device": "No such device in this PC",
    "needs_helper": "Needs the sensor helper (off or declined)",
    "unsupported_os": "Not supported on this operating system",
    "not_reported": "This PC does not report it",
    UNKNOWN: "Not known to this version of Dashb; an update may add it",
}


def reason_text(reason: str) -> str:
    return REASON_TEXT.get(reason, reason)


@dataclass(frozen=True)
class MetricReport:
    # name -> unit
    available: dict[str, str] = field(default_factory=dict)
    # name -> reason
    unavailable: dict[str, str] = field(default_factory=dict)

    def to_line(self) -> str:
        return json.dumps({_MARKER: [self.available, self.unavailable]})

    @classmethod
    def from_line(cls, line: str) -> Optional["MetricReport"]:
        """The report in a line of server output, or None if it is something else."""
        try:
            available, unavailable = json.loads(line)[_MARKER]
        except (ValueError, KeyError, TypeError):
            return None
        return cls(available, unavailable)

    def missing(self, patterns: Iterable[str]) -> dict[str, str]:
        """The patterns from a theme.json that match nothing on this PC, with the reason."""
        result = {}
        for pattern in patterns:
            if not self._find(pattern, self.available):
                # A device this PC lacks isn't listed, but its kind of metric is.
                plain = re.sub(r"\[.*\]", "", pattern)
                known = self._find(pattern, self.unavailable)
                if known:
                    result[pattern] = self.unavailable[known]
                elif plain != pattern and (
                    self._find(plain, self.available) or self._find(plain, self.unavailable)
                ):
                    result[pattern] = "no_device"
                else:
                    result[pattern] = UNKNOWN
        return result

    @staticmethod
    def _find(pattern: str, names: Iterable[str]) -> Optional[str]:
        if pattern.endswith("*"):
            return next((name for name in names if name.startswith(pattern[:-1])), None)
        return pattern if pattern in names else None
