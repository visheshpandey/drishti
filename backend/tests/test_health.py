import pytest

from app.health import aqi_category_india, cigarettes_per_day, guideline_multiple, health_fields


def test_cigarettes():
    assert cigarettes_per_day(22) == pytest.approx(1.0)
    assert cigarettes_per_day(0) == 0


@pytest.mark.parametrize("v,c", [(0, "Good"), (30, "Good"), (31, "Satisfactory"), (60, "Satisfactory"),
                                 (61, "Moderate"), (90, "Moderate"), (91, "Poor"), (120, "Poor"),
                                 (121, "Very Poor"), (250, "Very Poor"), (251, "Severe")])
def test_naqi(v, c):
    assert aqi_category_india(v) == c


def test_who():
    assert guideline_multiple(15) == pytest.approx(1.0)
    assert guideline_multiple(120) == pytest.approx(8.0)


def test_fields():
    assert health_fields(22)["cigarettes_per_day"] == 1.0
