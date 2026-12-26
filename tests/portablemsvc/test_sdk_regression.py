"""Regression tests for SDK manifest paths and incomplete installations."""

import json
from pathlib import Path

import pytest

from portablemsvc.install import install_msvc_components
from portablemsvc.install_status import is_version_installed, missing_sdk_files
from portablemsvc.manifest_items import get_sdk_packages
from portablemsvc.parse_manifest import parse_vs_manifest


def _manifest(separator: str, *, include_sdk: bool = True) -> dict:
    sdk_payloads = [
        {
            "fileName": f"Installers{separator}{name}",
            "url": "https://example.test/sdk.msi",
            "sha256": "0" * 64,
        }
        for name in get_sdk_packages(["x64"])
        if "Headers arm-" not in name
    ]
    return {
        "packages": [
            {
                "id": "Microsoft.VC.14.44.17.14.Tools.HostX64.TargetX64.base",
                "payloads": [],
            },
            {
                "id": "Microsoft.VisualStudio.Component.Windows11SDK.26100",
                "dependencies": {"Win11SDK_10.0.26100": "[10.0.0,11.0)"},
            },
            {
                "id": "Win11SDK_10.0.26100",
                "payloads": sdk_payloads if include_sdk else [],
            },
        ]
    }


@pytest.mark.parametrize("separator", ["/", "\\"])
def test_sdk_payload_paths(separator: str):
    result = parse_vs_manifest(_manifest(separator), host="x64", targets=["x64"])
    assert len(result["sdk_payloads"]) == 12
    assert "Windows SDK Desktop Libs x64-x86_en-us.msi" in result["sdk_payloads"]
    assert "Universal CRT Headers Libraries and Sources-x86_en-us.msi" in result["sdk_payloads"]


def test_empty_sdk_payloads_fail():
    with pytest.raises(ValueError, match="No Windows SDK installer payloads"):
        parse_vs_manifest(_manifest("/", include_sdk=False))


def _complete_sdk(root: Path) -> None:
    for path in missing_sdk_files(root, "10.0.26100.0", "x64", ["x64"]):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def _record_installation(root: Path, db_path: Path) -> None:
    db_path.write_text(
        json.dumps(
            {
                "existing-id": {
                    "path": str(root),
                    "msvc_toolset_version": "14.44",
                    "msvc_package_version": "14.44.17.14",
                    "msvc_vctools_version": "14.44.35207",
                    "sdk_version": "10.0.26100.0",
                    "sdk_build_number": "26100",
                    "host": "x64",
                    "targets": ["x64"],
                }
            }
        )
    )


def test_incomplete_sdk_installation_is_not_reused(tmp_path: Path):
    root = tmp_path / "toolchain"
    root.mkdir()
    db_path = tmp_path / "installed.json"
    _record_installation(root, db_path)

    assert is_version_installed("14.44", "26100", "x64", ["x64"], db_path) is None
    _complete_sdk(root)
    assert is_version_installed("14.44", "26100", "x64", ["x64"], db_path) == "existing-id"
    (root / "Windows Kits/10/Lib/10.0.26100.0/um/x64/kernel32.lib").unlink()
    assert is_version_installed("14.44", "26100", "x64", ["x64"], db_path) is None


def test_post_extract_missing_sdk_fails_before_registration(tmp_path: Path):
    with pytest.raises(ValueError, match="Incomplete Windows SDK"):
        install_msvc_components(
            tmp_path, {}, "x64", ["x64"], "14.44", "14.44.17.14", "26100", "10.0.26100.0"
        )


def test_post_extract_repair_runs_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from portablemsvc import install, install_status

    _complete_sdk(tmp_path)
    _record_installation(tmp_path, tmp_path / "installed.json")
    monkeypatch.setattr(install_status, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(install, "_detect_msvc_vctools_version", lambda *args: "14.44.35207")
    monkeypatch.setattr(install, "_setup_debug_crt", lambda *args: None)
    monkeypatch.setattr(install, "_setup_msdia140", lambda *args: None)
    monkeypatch.setattr(install, "_cleanup_unnecessary_files", lambda *args: None)
    monkeypatch.setattr(install, "_collect_tool_versions", lambda *args: {})
    setup_calls = []
    monkeypatch.setattr(
        install, "_create_setup_batch_files", lambda *args: setup_calls.append(args)
    )

    result = install_msvc_components(
        tmp_path, {}, "x64", ["x64"], "14.44", "14.44.17.14", "26100", "10.0.26100.0"
    )
    assert setup_calls
    assert result["install_id"] == "existing-id"
