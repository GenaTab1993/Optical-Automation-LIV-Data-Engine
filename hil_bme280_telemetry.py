import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List


@dataclass
class HardwareTelemetryPoint:
    sample_index: int
    ambient_temp_c: float
    pressure_hpa: float
    humidity_rh: float
    soc_temp_c: float
    undervoltage_detected: bool


class HardwareSafetyTelemetryBridge:
    """
    Hardware-in-the-Loop (HIL) telemetry bridge feeding real Bosch BME280
    and Raspberry Pi 3B+ SoC sensor logs into Thread 3 (Asynchronous Safety Supervisor)
    and normalizing laser diode L-I-V curves against ambient thermal drift.
    """

    def __init__(self, csv_path: Path, cutoff_temp_c: float = 45.0) -> None:
        self.csv_path = csv_path
        self.cutoff_temp_c = cutoff_temp_c
        self.records: List[HardwareTelemetryPoint] = self._load_csv()

    def _load_csv(self) -> List[HardwareTelemetryPoint]:
        rows = list(csv.DictReader(self.csv_path.open("r", encoding="utf-8")))
        return [
            HardwareTelemetryPoint(
                sample_index=int(r["sample_index"]),
                ambient_temp_c=float(r["ambient_temp_c"]),
                pressure_hpa=float(r["pressure_hpa"]),
                humidity_rh=float(r["humidity_rh"]),
                soc_temp_c=float(r["soc_temp_c"]),
                undervoltage_detected=r["undervoltage_detected"].strip().lower() == "true",
            )
            for r in rows
        ]

    def evaluate_thread3_safety_interlock(self) -> Dict[str, object]:
        """Evaluates real hardware telemetry against the 45.0°C emergency cutoff ceiling."""
        max_soc_c = max(r.soc_temp_c for r in self.records)
        mean_amb_c = sum(r.ambient_temp_c for r in self.records) / len(self.records)
        drift_c = self.records[-1].ambient_temp_c - self.records[0].ambient_temp_c
        any_uv = any(r.undervoltage_detected for r in self.records)
        emergency_triggered = (max_soc_c >= self.cutoff_temp_c) or any_uv

        return {
            "interlock_passed": not emergency_triggered,
            "emergency_interrupt_triggered": emergency_triggered,
            "cutoff_ceiling_c": self.cutoff_temp_c,
            "measured_max_soc_temp_c": round(max_soc_c, 2),
            "measured_mean_ambient_temp_c": round(mean_amb_c, 3),
            "measured_thermal_drift_c": round(drift_c, 4),
            "sample_count": len(self.records),
        }

    @staticmethod
    def compensate_liv_threshold_current(
        measured_ith_ma: float,
        measured_temp_c: float,
        reference_temp_c: float = 25.0,
        characteristic_t0_k: float = 85.0,
    ) -> float:
        """
        Normalizes laser diode threshold current I_th from live BME280 ambient temperature
        to standard 25.0°C reference using the exponential Pankove relation:
            I_th(T_ref) = I_th(T) * exp((T_ref - T) / T_0)
        """
        delta_t = reference_temp_c - measured_temp_c
        normalized_ith = measured_ith_ma * math.exp(delta_t / characteristic_t0_k)
        return round(normalized_ith, 4)
