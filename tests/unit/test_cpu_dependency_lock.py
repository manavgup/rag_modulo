"""Regression coverage for the CPU-only Linux dependency lock (issue #767)."""

import tomllib
from pathlib import Path
from typing import Any

import pytest
from packaging.markers import Marker

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def locked_packages() -> list[dict[str, Any]]:
    """Read the real committed Poetry lock, independently of local hardware."""
    lock_path = Path(__file__).resolve().parents[2] / "poetry.lock"
    return tomllib.loads(lock_path.read_text(encoding="utf-8"))["package"]


def _active_packages(locked_packages: list[dict[str, Any]], system: str, machine: str) -> list[dict[str, Any]]:
    environment = {"platform_system": system, "platform_machine": machine, "python_version": "3.12"}
    return [
        package
        for package in locked_packages
        if package["name"] in ("torch", "torchvision")
        and (not package.get("markers") or Marker(package["markers"]).evaluate(environment))
    ]


def _only_package(packages: list[dict[str, Any]], name: str) -> dict[str, Any]:
    matches = [package for package in packages if package["name"] == name]
    assert len(matches) == 1, f"Expected exactly one active {name} package, found {matches}"
    return matches[0]


def test_linux_x86_64_lock_uses_cpu_wheels(locked_packages: list[dict[str, Any]]) -> None:
    packages = _active_packages(locked_packages, "Linux", "x86_64")

    for name in ("torch", "torchvision"):
        package = _only_package(packages, name)
        assert package["version"].endswith("+cpu")
        assert package["source"]["url"] == "https://download.pytorch.org/whl/cpu"
        assert any("cp312" in file["file"] and "x86_64" in file["file"] for file in package["files"])

    # The universal lock should not contain CUDA or Triton dependencies at all;
    # they are unnecessary even if the CPU environment's markers skip them.
    assert not any(package["name"].startswith("nvidia-") or package["name"] == "triton" for package in locked_packages)


@pytest.mark.parametrize(
    ("system", "machine", "wheel_platform"),
    [
        ("Darwin", "arm64", "macosx_11_0_arm64"),
        ("Linux", "aarch64", "manylinux_2_28_aarch64"),
        ("Windows", "AMD64", "win_amd64"),
    ],
)
def test_other_supported_platforms_keep_upstream_wheels(
    locked_packages: list[dict[str, Any]], system: str, machine: str, wheel_platform: str
) -> None:
    linux_cpu = _active_packages(locked_packages, "Linux", "x86_64")
    packages = _active_packages(locked_packages, system, machine)

    for name in ("torch", "torchvision"):
        package = _only_package(packages, name)
        cpu_package = _only_package(linux_cpu, name)
        assert package["version"] == cpu_package["version"].removesuffix("+cpu")
        assert "source" not in package
        assert any("cp312" in file["file"] and wheel_platform in file["file"] for file in package["files"])
