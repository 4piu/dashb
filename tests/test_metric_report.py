import os
import unittest
from unittest.mock import patch

from dashb.metric_report import MetricReport
from dashb.probe import lhm


class MetricReportTests(unittest.TestCase):
    report = MetricReport(
        {"cpu.utilization": "%", "gpu.clock": "MHz", "gpu[0].clock": "MHz"},
        {"cpu.temperature": "needs_helper", "swap.used": "not_reported"},
    )

    def test_round_trip_and_other_output(self):
        self.assertEqual(MetricReport.from_line(self.report.to_line() + "\r\n"), self.report)
        for line in ("", "hello", "[1]", "3", '{"a": 1}', '{"dashb-metrics": 1}'):
            self.assertIsNone(MetricReport.from_line(line), line)

    def test_missing(self):
        fine = ["cpu.utilization", "gpu.*", "gpu[0].clock", "cpu.*", "*"]
        self.assertEqual(self.report.missing(fine), {})
        self.assertEqual(
            self.report.missing(
                ["cpu.temperature", "swap.*", "gpu[1].clock", "npu.load", "npu.*"]
            ),
            {
                "cpu.temperature": "needs_helper",
                "swap.*": "not_reported",
                "gpu[1].clock": "no_device",
                "npu.load": "unknown",
                "npu.*": "unknown",
            },
        )


class HelperSwitchTests(unittest.TestCase):
    def test_off_never_looks_for_a_helper(self):
        with (
            patch.object(lhm, "_client", None),
            patch.object(lhm, "_client_checked", False),
            patch.object(lhm, "_find_elevated_helper_path") as elevated,
            patch.object(lhm, "_find_helper_commands") as plain,
            patch.dict(os.environ, {lhm.ENABLED_ENV: "0"}),
        ):
            self.assertEqual(lhm.list_sensors(), [])
            elevated.assert_not_called()
            plain.assert_not_called()


if __name__ == "__main__":
    unittest.main()
