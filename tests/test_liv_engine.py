import pytest
from liv_engine import (
    clean_liv_dataframe,
    extract_lasing_parameters,
    check_thermal_safety,
    run_simulated_liv_sweep,
)


def test_clean_liv_dataframe_filters_invalid_rows():
    raw = {
        "current_ma": [-2.0, 0.0, 5.0, None],
        "power_mw": [10.0, 0.0, 320.0, 50.0],
    }
    df = clean_liv_dataframe(raw)
    assert len(df) == 2
    assert list(df["current_a"]) == [0.0, 0.005]
    assert list(df["power_w"]) == [0.0, 0.320]


def test_extract_lasing_parameters_accuracy():
    results, aborted = run_simulated_liv_sweep()
    assert aborted is False

    df_clean = clean_liv_dataframe(results)
    params = extract_lasing_parameters(df_clean, min_lasing_current_ma=4.0)

    # Above 3 mA, P(mW) = (I - 3) * 160 -> Slope = 160 W/A, Threshold = 3.0 mA
    assert params["slope_efficiency_w_per_a"] == pytest.approx(160.0, rel=1e-3)
    assert params["threshold_current_ma"] == pytest.approx(3.0, rel=1e-2)


@pytest.mark.parametrize(
    "temps,max_limit,expected_breach",
    [
        ([25.0, 30.0, 44.9], 45.0, False),
        ([25.0, 45.1, 46.0], 45.0, True),
        ([50.0], 45.0, True),
    ],
)
def test_thermal_safety_thresholds(temps, max_limit, expected_breach):
    assert check_thermal_safety(temps, max_temp_c=max_limit) is expected_breach


def test_emergency_thermal_abort_stops_sweep_early():
    overheating_profile = [25.0, 48.5, 52.0]
    results, aborted = run_simulated_liv_sweep(temperatures_c=overheating_profile, max_temp_c=45.0)
    assert aborted is True
    assert len(results["current_ma"]) < 11
