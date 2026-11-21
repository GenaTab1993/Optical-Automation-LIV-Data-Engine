import threading
import queue
import time
import pyvisa
import pandas as pd
import numpy as np
from scipy.optimize import curve_fit


def linear_laser_model(current_a: np.ndarray, slope: float, intercept: float) -> np.ndarray:
    """Linear electro-optical model above lasing threshold: P(I) = slope * I + intercept."""
    return slope * current_a + intercept


def clean_liv_dataframe(raw_results: dict) -> pd.DataFrame:
    """Validate raw sweep measurements and convert mA/mW to SI units (A/W)."""
    df_raw = pd.DataFrame(raw_results)
    df_clean = df_raw.dropna(subset=["current_ma", "power_mw"]).copy()
    df_clean = df_clean[df_clean["current_ma"] >= 0.0].copy()
    df_clean["current_a"] = df_clean["current_ma"] / 1000.0
    df_clean["power_w"] = df_clean["power_mw"] / 1000.0
    return df_clean


def extract_lasing_parameters(df_clean: pd.DataFrame, min_lasing_current_ma: float = 4.0) -> dict:
    """Fit linear model above threshold and compute slope efficiency and threshold current."""
    lasing_data = df_clean[df_clean["current_ma"] >= min_lasing_current_ma].copy()
    if len(lasing_data) < 2:
        raise ValueError("Insufficient lasing data points above threshold for curve fitting.")

    popt, pcov = curve_fit(linear_laser_model, lasing_data["current_a"], lasing_data["power_w"])
    slope, intercept = float(popt[0]), float(popt[1])
    perr = np.sqrt(np.diag(pcov))

    # Threshold current I_th where P(I_th) = 0 -> I_th = -intercept / slope
    threshold_current_a = -intercept / slope if slope != 0 else np.nan

    return {
        "slope_efficiency_w_per_a": slope,
        "slope_error": float(perr[0]),
        "intercept_w": intercept,
        "intercept_error": float(perr[1]),
        "threshold_current_ma": float(threshold_current_a * 1000.0),
    }


def check_thermal_safety(temperatures_c: list[float], max_temp_c: float = 45.0) -> bool:
    """Return True if thermal breach (> max_temp_c) is detected, False if safe."""
    return any(temp > max_temp_c for temp in temperatures_c)


def run_simulated_liv_sweep(
    current_steps_ma: list[float] | None = None,
    temperatures_c: list[float] | None = None,
    max_temp_c: float = 45.0,
) -> tuple[dict, bool]:
    """Execute deterministic tri-thread simulated LIV sweep with thermal safety interlock."""
    if current_steps_ma is None:
        current_steps_ma = [float(i) for i in range(11)]
    if temperatures_c is None:
        temperatures_c = [24.5, 25.1, 25.8, 26.2, 27.0, 27.4, 28.1, 28.5, 29.0, 29.2, 29.5]

    data_queue = queue.Queue()
    step_ready_event = threading.Event()
    step_processed_event = threading.Event()
    emergency_interrupt = threading.Event()
    sweep_active = True
    collected_results = {"current_ma": [], "power_mw": []}

    rm = pyvisa.ResourceManager("@sim")

    def source_worker():
        nonlocal sweep_active
        device_source = None
        try:
            device_source = rm.open_resource("GPIB0::19::INSTR")
            device_source.write("*RST")
            device_source.write(":SOUR:CURR:PROT 0.1")

            for idx, i_target in enumerate(current_steps_ma):
                if emergency_interrupt.is_set():
                    break
                if idx > 0:
                    while not step_processed_event.wait(timeout=0.05):
                        if emergency_interrupt.is_set():
                            break
                    if emergency_interrupt.is_set():
                        break
                    step_processed_event.clear()

                device_source.write(f"CURR {i_target}")
                data_queue.put(i_target)
                step_ready_event.set()
                time.sleep(0.01)

            step_processed_event.wait(timeout=0.2)
            device_source.write("OUTP OFF")
        finally:
            if device_source is not None:
                device_source.close()
            sweep_active = False
            step_ready_event.set()

    def receiver_worker():
        device_sensor = None
        try:
            device_sensor = rm.open_resource("GPIB0::22::INSTR")
            device_sensor.write("*RST")
            while sweep_active or not data_queue.empty():
                if emergency_interrupt.is_set():
                    break
                while not step_ready_event.wait(timeout=0.05):
                    if emergency_interrupt.is_set() or (not sweep_active and data_queue.empty()):
                        break
                step_ready_event.clear()
                if (not sweep_active and data_queue.empty()) or emergency_interrupt.is_set():
                    break
                try:
                    current_step = data_queue.get_nowait()
                    power_mw = current_step * 10.0 if current_step <= 3.0 else (current_step - 3.0) * 160.0
                    collected_results["current_ma"].append(current_step)
                    collected_results["power_mw"].append(max(0.0, power_mw))
                    data_queue.task_done()
                except queue.Empty:
                    continue
                step_processed_event.set()
        finally:
            if device_sensor is not None:
                device_sensor.close()

    def thermal_worker():
        for temp in temperatures_c:
            if not sweep_active:
                break
            if temp > max_temp_c:
                emergency_interrupt.set()
                break
            time.sleep(0.02)

    threads = [
        threading.Thread(target=source_worker),
        threading.Thread(target=receiver_worker),
        threading.Thread(target=thermal_worker),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    return collected_results, emergency_interrupt.is_set()
