import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "physical_counter", Path(__file__).with_name("device.py")
)
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)


def test_controls():
    node = (
        '<node package="'
        + dev.PKG
        + '" enabled="true" clickable="true" bounds="[10,20][50,80]" '
    )
    xml = (
        "<hierarchy>"
        + node
        + 'text="Count: 2"/>'
        + node
        + 'content-desc="Reset counter"/>'
        + node
        + 'content-desc="Increment counter"/></hierarchy>'
    )
    assert dev.controls(xml) == (2, {"Reset": ("30", "50"), "Increment": ("30", "50")})
    for bad in [
        xml.replace(dev.PKG, "other", 1),
        xml.replace("Reset", "Increment"),
        xml.replace("50,80", "0,0"),
    ]:
        with pytest.raises(RuntimeError):
            dev.controls(bad)


@pytest.mark.parametrize(
    "bad", ["emulator-5554", "all", "192.168.1.1:5555", "mumu:0", "mumu:12;id"]
)
def test_selection(bad):
    with pytest.raises(RuntimeError):
        dev.select(bad)


def test_bad_hash(tmp_path, monkeypatch):
    apk = tmp_path / "fake.apk"
    apk.write_bytes(b"other")
    monkeypatch.setattr(dev, "APK", apk)
    with pytest.raises(RuntimeError, match="Unapproved"):
        dev.check_apk()


def test_package_path():
    base = f"{dev.PKG}-a_Bc==/base.apk"
    assert dev.sample_path("/data/app/~~xyz==/" + base)
    assert dev.sample_path("/data/app/" + base)
    assert not dev.sample_path("/data/app/../" + base)
    assert not dev.sample_path("/data/app/~~xyz==/other-app/base.apk")
