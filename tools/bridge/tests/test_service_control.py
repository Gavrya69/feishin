from pathlib import Path

def test_service_controls_use_scm_and_wait_for_pending_states():
    bridge_root = Path(__file__).resolve().parents[1]
    common = (bridge_root / "scripts" / "service-common.ps1").read_text(encoding="utf-8-sig")
    start = (bridge_root / "start.ps1").read_text(encoding="utf-8-sig")
    stop = (bridge_root / "stop.ps1").read_text(encoding="utf-8-sig")

    assert "Start-Service -Name 'FeishinBridge'" in common
    assert "sc stop 'FeishinBridge'" in common
    assert 'Stop-FeishinBridgeOwnedProcessTree -BridgeRoot $BridgeRoot' in common
    assert "Wait-FeishinBridgeServiceState -DesiredState 'Stopped' -TimeoutSeconds 75" in common
    assert "Wait-FeishinBridgeServiceState" in common
    assert "Start-FeishinBridgeService -BridgeRoot $BridgeRoot" in start
    assert "Stop-FeishinBridgeService -BridgeRoot $BridgeRoot" in stop
    # start/stop must not spawn a second WinSW wrapper process for control commands.
    assert "& $wrapper $Command" in common  # retained only for install/uninstall
    assert "Invoke-FeishinBridgeWrapper -BridgeRoot $BridgeRoot -Command 'stop'" not in stop
    assert "& $ServiceExe stop" not in (bridge_root / "scripts" / "install-service.ps1").read_text(encoding="utf-8-sig")

def test_service_permissions_helper_preserves_current_user_sid_and_utf8_bom():
    bridge_root = Path(__file__).resolve().parents[1]
    helper = bridge_root / "scripts" / "grant-service-control.ps1"
    common = (bridge_root / "scripts" / "service-common.ps1").read_text(encoding="utf-8-sig")
    assert helper.read_bytes().startswith(b"\xef\xbb\xbf")
    content = helper.read_text(encoding="utf-8-sig")
    assert "-UserSid $UserSid" in content
    assert "Grant-FeishinBridgeServiceControl" in common
    assert "0x34" in common


def test_service_permission_patch_verifies_acl_and_reports_localized_access_errors():
    bridge_root = Path(__file__).resolve().parents[1]
    common = (bridge_root / "scripts" / "service-common.ps1").read_text(encoding="utf-8-sig")
    helper_path = bridge_root / "scripts" / "grant-service-control.ps1"
    helper = helper_path.read_text(encoding="utf-8-sig")

    assert "RawSecurityDescriptor" not in common
    assert "updatedSddl" in common
    assert "sc.exe sdset" in common
    assert "Test-FeishinBridgeControlAce" in common
    assert "0x34" in common
    assert "SERVICE_QUERY_STATUS/START/STOP" in common
    assert "не удалось открыть службу" in common
    assert "Test-FeishinBridgeAccessDenied -ErrorRecord $_" in common
    assert "SUCCESS:" in helper
    assert "FAILED:" in helper
    assert "$elevated.ExitCode -ne 0" in helper
    assert helper_path.read_bytes().startswith(b"\xef\xbb\xbf")
