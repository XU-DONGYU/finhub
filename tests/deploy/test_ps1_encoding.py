"""P2-7: deploy-remote.ps1 encoding is explicit and Windows PowerShell 5.1 safe."""

from __future__ import annotations

from conftest import REPO_ROOT

BOM = b"\xef\xbb\xbf"


def test_ps1_is_utf8_with_bom_and_usage_is_consistent() -> None:
    path = REPO_ROOT / "deploy" / "deploy-remote.ps1"
    data = path.read_bytes()

    assert data.startswith(BOM), "Windows PowerShell 5.1 needs a UTF-8 BOM for Chinese comments"
    text = data.decode("utf-8-sig")
    assert "\ufffd" not in text
    assert "UTF-8 with BOM" in text
    assert "Windows PowerShell" in text
    # The primary usage example must be executable by Windows PowerShell 5.1.
    assert "powershell -NoProfile -ExecutionPolicy Bypass -File" in text
    assert "PowerShell 7+" in text
    # The here-string is CRLF in the repo; the payload sent to Linux bash must be LF.
    assert '$remote.Replace("`r`n", "`n")' in text
