from pathlib import Path
import xml.etree.ElementTree as ET


def test_winsw_service_config_uses_bridge_runner_and_graceful_stop():
    bridge_root = Path(__file__).resolve().parents[1]
    config_path = bridge_root / "FeishinBridge.xml"
    root = ET.parse(config_path).getroot()

    assert root.findtext("id") == "FeishinBridge"
    assert root.findtext("name") == "Feishin Bridge"
    assert root.findtext("startmode") == "Automatic"
    assert root.findtext("executable").endswith(r".venv\Scripts\python.exe")
    assert root.findtext("startarguments") == "-m bridge.runner"
    assert root.findtext("stopexecutable") == root.findtext("executable")
    assert root.findtext("stoparguments") == "-m bridge.service_stop"
    assert root.findtext("stoptimeout") == "70 sec"
    assert len(root.findall("onfailure")) == 3
    assert root.find("log[@mode='roll-by-size']") is not None
    assert root.find("env[@name='PYTHONPATH']").attrib["value"] == "%BASE%"
    assert (bridge_root / "bridge" / "service_stop.py").is_file()


def test_powershell_scripts_have_a_single_utf8_bom():
    bridge_root = Path(__file__).resolve().parents[1]
    scripts = list(bridge_root.rglob("*.ps1"))
    assert scripts
    for path in scripts:
        data = path.read_bytes()
        assert data.startswith(b"\xef\xbb\xbf"), f"missing UTF-8 BOM: {path}"
        assert not data[3:].startswith(b"\xef\xbb\xbf"), f"duplicate UTF-8 BOM: {path}"


def test_service_installer_refuses_a_busy_bridge_port():
    bridge_root = Path(__file__).resolve().parents[1]
    script = (bridge_root / "scripts" / "install-service.ps1").read_text(encoding="utf-8-sig")
    assert "function Test-BridgePortAvailable" in script
    assert "TcpListener" in script
    assert "не буду регистрировать службу" in script.lower()
