"""Fail the canonical runtime image if the installed main group drifts from Poetry's lock."""

import importlib.metadata as metadata
import platform
import sys
import tomllib
from pathlib import Path
from typing import Any

from packaging.markers import Marker, default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version


def expected_main_packages(lock: dict[str, Any], environment: dict[str, str]) -> dict[str, str]:
    """Resolve lock v2.1 main-group package markers for this exact interpreter."""
    if lock["metadata"]["lock-version"] != "2.1":
        raise ValueError("Expected Poetry lock format 2.1; review marker handling before changing it")
    expected: dict[str, str] = {}
    for package in lock["package"]:
        if "main" not in package["groups"]:
            continue
        if package["optional"]:
            raise ValueError("Optional main dependency introduced; review extras/marker evaluation")
        marker = package.get("markers")
        if isinstance(marker, dict):
            marker = marker["main"]
        if marker and not Marker(marker).evaluate(environment=environment):
            continue
        name = canonicalize_name(package["name"])
        if name in expected:
            raise ValueError(f"Multiple applicable locked main versions for {name}")
        expected[name] = package["version"]
    return expected


def verify_versions(expected: dict[str, str], installed: dict[str, str]) -> None:
    """Require every locked main package and no untracked runtime distributions."""
    missing = sorted(expected.keys() - installed.keys())
    extra = sorted(installed.keys() - expected.keys() - {"pip"})  # venv bootstrap only
    drift = sorted(
        f"{name}: expected {expected[name]}, installed {installed[name]}"
        for name in expected.keys() & installed.keys()
        if Version(expected[name]) != Version(installed[name])
    )
    if missing or extra or drift:
        raise ValueError(f"Runtime lock mismatch: missing={missing}; extra={extra}; drift={drift}")


def installed_distributions() -> dict[str, str]:
    """Keep metadata intact and reject multiple installed versions of a distribution."""
    versions: dict[str, str] = {}
    for dist in metadata.distributions():
        name = canonicalize_name(dist.metadata["Name"])
        if name in versions:
            raise ValueError(f"Duplicate installed distribution: {name}")
        versions[name] = dist.version
    return versions


def verify_imports(lock: dict[str, Any], installed: dict[str, str]) -> None:
    """Probe the witnessed driver failure and CPU/vision entrypoints without network/model use."""
    # Check the actual default dialect used by database.py; constructing an
    # engine imports the driver but does not connect to a database.
    import PIL.Image
    import torch
    import torchvision
    from sqlalchemy import create_engine
    from transformers import AutoModelForImageTextToText

    engine = create_engine("postgresql+psycopg2://test:test@localhost:5432/test")
    try:
        if engine.dialect.driver != "psycopg2":
            raise ValueError(f"Unexpected PostgreSQL driver: {engine.dialect.driver}")
    finally:
        engine.dispose()

    # Check all requirements of the locked vision extra rather than re-resolve
    # it. At present that extra requires precisely Pillow, already locked main.
    transformers = next(package for package in lock["package"] if package["name"] == "transformers")
    for entry in transformers["extras"]["vision"]:
        requirement = Requirement(entry)
        if requirement.marker and not requirement.marker.evaluate():
            continue
        version = installed.get(canonicalize_name(requirement.name))
        if version is None or not requirement.specifier.contains(version):
            raise ValueError(f"Locked Transformers vision dependency not satisfied: {entry}")
    if not callable(AutoModelForImageTextToText) or not callable(PIL.Image.open):
        raise ValueError("Transformers/Pillow vision entrypoints unavailable")

    if platform.system() == "Linux" and platform.machine() == "x86_64":
        if not (Version(torch.__version__).local == "cpu" and Version(torchvision.__version__).local == "cpu"):
            raise ValueError("Linux x86_64 must use the locked CPU Torch and torchvision wheels")
        if torch.version.cuda is not None or any(name.startswith("nvidia-") for name in installed):
            raise ValueError("Unexpected CUDA runtime in the Linux x86_64 production image")
        print(f"CPU Torch {torch.__version__}, torchvision {torchvision.__version__}")
    print("PostgreSQL psycopg2 driver and locked Transformers vision imports succeeded (no services contacted)")


def main() -> None:
    lock = tomllib.loads(Path(sys.argv[1]).read_text())
    expected = expected_main_packages(lock, default_environment())
    installed = installed_distributions()
    verify_versions(expected, installed)
    print(f"Verified {len(expected)} locked main package versions for {platform.system()} {platform.machine()}")
    verify_imports(lock, installed)


if __name__ == "__main__":
    main()
