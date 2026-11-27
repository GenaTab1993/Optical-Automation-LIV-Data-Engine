from pathlib import Path
import pytest
from hil_bme280_telemetry import HardwareSafetyTelemetryBridge


def test_live_bme280_telemetry_passes_thread3_safety() -> None:
    bridge = HardwareSafetyTelemetryBridge(Path("data/bme280_live_telemetry.csv"), cutoff_temp_c=45.0)
    res = bridge.evaluate_thread3_safety_interlock()
    assert res["sample_count"] == 120
    assert res["interlock_passed"] is True
    assert res["emergency_interrupt_triggered"] is False


def test_thread3_emergency_cutoff_triggers_above_45c() -> None:
    bridge = HardwareSafetyTelemetryBridge(Path("data/bme280_live_telemetry.csv"), cutoff_temp_c=40.0)
    res = bridge.evaluate_thread3_safety_interlock()
    assert res["emergency_interrupt_triggered"] is True


def test_liv_threshold_thermal_normalization() -> None:
    ith_25c = HardwareSafetyTelemetryBridge.compensate_liv_threshold_current(
        measured_ith_ma=18.42, measured_temp_c=24.429, reference_temp_c=25.0, characteristic_t0_k=85.0
    )
    assert ith_25c > 18.42
    assert pytest.approx(ith_25c, rel=1e-3) == 18.5441
