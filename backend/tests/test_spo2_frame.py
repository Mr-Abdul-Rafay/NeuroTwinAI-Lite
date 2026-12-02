import pytest
from pydantic import ValidationError

from app.routes.live import DeviceFrame


def _base():
    return {"fs": 250, "ch1": [0.1] * 25, "ch2": [0.2] * 25, "off1": 0, "off2": 0, "hr": 72.0}


def test_spo2_optional_and_accepted_in_range():
    assert DeviceFrame(**_base()).spo2 is None
    f = DeviceFrame(**{**_base(), "spo2": 97.0, "temp": 36.5})
    assert f.spo2 == 97.0


@pytest.mark.parametrize("bad", [49.9, 100.5, float("nan"), float("inf")])
def test_spo2_out_of_range_rejected(bad):
    with pytest.raises(ValidationError):
        DeviceFrame(**{**_base(), "spo2": bad})
