import re
import unittest
from pathlib import Path
from unittest.mock import patch

from dashb.probe import PROBE_MODULES, build_metric_catalog, cpu, gpu, lhm
from dashb.probe.types import device_metric, split_metric

SPEC = Path(__file__).resolve().parent.parent / "docs" / "metrics.md"
REASONS = {"no_device", "needs_helper", "unsupported_os", "not_reported"}


def known_metrics() -> dict[str, str]:
    return {
        name: meta["unit"] for module in PROBE_MODULES for name, meta in module.METRICS.items()
    }


class MetricContractTests(unittest.TestCase):
    def test_metrics_and_units_match_the_published_list(self):
        # Themes depend on these. Adding is fine; renaming or removing is not.
        table = SPEC.read_text(encoding="utf-8").split("## List")[1]
        published = dict(re.findall(r"^\| `([^`]+)` \| (\S+) \|", table, re.M))
        self.assertEqual(known_metrics(), published)

    def test_device_names_round_trip(self):
        for device in ("0", "PhysicalDrive0", "Ethernet 2", "odd].name[x]"):
            name = device_metric("network", device, "send_rate")
            self.assertEqual(split_metric(name), ("network", device, "send_rate"))
        self.assertEqual(split_metric("gpu.memory.used"), ("gpu", None, "memory.used"))
        with self.assertRaises(KeyError):
            split_metric("nonsense")


class CatalogTests(unittest.TestCase):
    def setUp(self):
        for target, name, value in (
            (cpu, "_supported_metrics", None),
            (cpu, "_lhm_cpu_sensor_ids", None),
            (gpu, "_lhm_gpu_sensor_ids", None),
            (lhm, "_client", None),
            (lhm, "_client_checked", True),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_every_metric_is_available_or_has_a_reason(self):
        with patch.object(gpu, "_gpu_inventory", return_value=()):
            catalog = build_metric_catalog()
        plain = {name for name in catalog.metrics if "[" not in name}
        self.assertEqual(plain | set(catalog.unavailable), set(known_metrics()))
        self.assertFalse(plain & set(catalog.unavailable))
        self.assertLessEqual(set(catalog.unavailable.values()), REASONS)
        self.assertIn("gpu.temperature", catalog.unavailable)

    def test_missing_helper_is_the_reason_on_windows(self):
        with patch.object(cpu, "WINDOWS", True):
            self.assertEqual(cpu.unavailable_reason("cpu.temperature"), "needs_helper")
            sensor = lhm.Sensor("/x", "x", "Load", 1.0, "x", "Cpu")
            with patch.object(lhm, "list_sensors", return_value=[sensor]):
                self.assertEqual(
                    cpu.unavailable_reason("cpu.temperature"), "not_reported"
                )

    def test_clock_falls_back_to_the_core_average(self):
        cores = [
            lhm.Sensor(f"/c/{i}", f"Core #{i}", "Clock", 4000.0 + i, "x", "Cpu")
            for i in (1, 2)
        ]
        ids = cpu._match_cpu_sensor_ids(cores)
        self.assertEqual(ids["cpu.clock.per_core"], ["/c/1", "/c/2"])
        with (
            patch.object(cpu, "_lhm_cpu_sensor_ids", ids),
            patch.object(lhm, "read_sensors", return_value={"/c/1": 4000.0, "/c/2": 4400.0}),
        ):
            self.assertEqual(cpu._read_lhm_value("cpu.clock"), 4200.0)

    def test_every_available_metric_can_be_collected(self):
        with patch.object(gpu, "_gpu_inventory", return_value=()):
            catalog = build_metric_catalog()
            for name in catalog.metrics:
                module = next(m for m in PROBE_MODULES if m.supports_metric(name))
                module.collect_metric(name)


if __name__ == "__main__":
    unittest.main()
