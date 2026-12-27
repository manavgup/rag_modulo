"""Regression coverage for the documented local infrastructure startup target."""

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit


class TestLocalDevInfraVolumes(unittest.TestCase):
    """Exercise make with an isolated checkout and a Docker CLI stand-in."""

    def setUp(self) -> None:
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        repo = Path(__file__).resolve().parents[2]
        for name in ("Makefile", "docker-compose-infra.yml", "scripts/infra-compose.sh"):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / name, target)

        (self.root / "scripts/check-dev-infra.py").write_text(
            "# Storage-only fixture: verify actual Compose selector startup.\n"
            "# Functional readiness is tested separately by test_dev_infra_readiness.py.\n"
            "import subprocess, sys\n"
            'assert sys.argv[1:] == ["--start"]\n'
            'result = subprocess.run(["bash", "scripts/infra-compose.sh", "up", "-d"], check=False)\n'
            "if result.returncode:\n"
            '    print(f"Compose startup: exit {result.returncode}", file=sys.stderr)\n'
            "    sys.exit(1)\n"
        )
        self.post_start = json.loads((repo / ".devcontainer/devcontainer.json").read_text())["postStartCommand"]
        compose = yaml.safe_load((self.root / "docker-compose-infra.yml").read_text())
        self.bind_dirs = [
            Path(spec["driver_opts"]["device"].replace("${PWD}/", ""))
            for spec in compose["volumes"].values()
            if "bind" in spec.get("driver_opts", {}).get("o", "").split(",")
        ]
        self.assertTrue(self.bind_dirs, "No infrastructure bind mounts discovered")

        # Never contact a Docker daemon. Require the directories to exist when
        # the actual Make recipe invokes Compose, not merely when Make exits.
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        fake_docker = fake_bin / "docker"
        fake_docker.write_text(
            f"#!{sys.executable}\n"
            + textwrap.dedent(
                """\
                import json
                import os
                import sys
                from pathlib import Path

                args = sys.argv[1:]
                if args == ["compose", "version", "--short"]:
                    print("2.40.3")
                    sys.exit(0)
                if args in (["compose", "version"], ["buildx", "version"]):
                    sys.exit(0)
                if args[:1] == ["ps"]:
                    sys.exit(0)
                if args[:3] == ["compose", "-f", "docker-compose-infra.yml"]:
                    with Path("compose-invocations.log").open("a") as log:
                        log.write(args[3] + "\\n")
                    missing = [p for p in json.loads(os.environ["INFRA_BIND_DIRS"])
                               if not Path(p).is_dir()]
                    if missing:
                        print(f"Missing bind directories: {missing}", file=sys.stderr)
                        sys.exit(1)
                    sys.exit(int(os.environ["INFRA_COMPOSE_EXIT"]))
                print(f"Unexpected docker invocation: {args}", file=sys.stderr)
                sys.exit(1)
                """
            )
        )
        fake_docker.chmod(0o700)
        self.env = {
            **os.environ,
            "PWD": str(self.root),
            "CODESPACES": "false",
            "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
            "INFRA_BIND_DIRS": json.dumps([str(path) for path in self.bind_dirs]),
            "INFRA_COMPOSE_EXIT": "0",
        }

    def run_make(self, target: str = "local-dev-infra") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["make", target],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def run_post_start(self, compose_exit: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            shlex.split(self.post_start),
            cwd=self.root,
            env={**self.env, "INFRA_COMPOSE_EXIT": str(compose_exit)},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_creates_every_bind_directory_before_compose(self) -> None:
        """A new checkout has no volume directories before its first start."""
        self.assertFalse((self.root / "volumes").exists())
        result = self.run_make()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for directory in self.bind_dirs:
            self.assertTrue((self.root / directory).is_dir(), str(directory))
        self.assertEqual((self.root / "compose-invocations.log").read_text(), "up\n")

    def test_repeat_start_preserves_existing_data_and_permissions(self) -> None:
        """The preparation must not chmod or delete an existing volume."""
        volume = self.root / "volumes" / "postgres"
        volume.mkdir(parents=True)
        volume.chmod(0o750)
        marker = volume / "existing-data"
        marker.write_text("preserve me")
        for _ in range(2):
            result = self.run_make()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(marker.read_text(), "preserve me")
        self.assertEqual(stat.S_IMODE(volume.stat().st_mode), 0o750)
        self.assertEqual((self.root / "compose-invocations.log").read_text(), "up\nup\n")

    def test_prepare_target_can_be_used_without_starting_compose(self) -> None:
        """Prepare local bind directories without starting Compose."""
        result = self.run_make("create-infra-volumes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for directory in self.bind_dirs:
            self.assertTrue((self.root / directory).is_dir(), str(directory))
        self.assertFalse((self.root / "compose-invocations.log").exists())

    def test_post_start_prepares_clean_and_repeated_checkout(self) -> None:
        """Non-Codespaces devcontainers retain their existing local bind behavior."""
        self.assertFalse((self.root / "volumes").exists())
        first = self.run_post_start()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        for directory in self.bind_dirs:
            self.assertTrue((self.root / directory).is_dir(), str(directory))
        volume = self.root / "volumes" / "postgres"
        volume.chmod(0o750)
        marker = volume / "existing-post-start-data"
        marker.write_text("preserve me")
        second = self.run_post_start()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(marker.read_text(), "preserve me")
        self.assertEqual(stat.S_IMODE(volume.stat().st_mode), 0o750)
        self.assertEqual((self.root / "compose-invocations.log").read_text(), "up\nup\n")

    def test_post_start_stops_before_compose_when_preparation_fails(self) -> None:
        """An existing file blocking a bind directory must not launch Compose."""
        volume_root = self.root / "volumes"
        volume_root.mkdir()
        blocked = volume_root / "redis"
        blocked.write_text("do not delete")
        result = self.run_post_start()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "compose-invocations.log").exists())
        self.assertEqual(blocked.read_text(), "do not delete")
        self.assertNotIn("Infrastructure containers started", result.stdout)

    def test_post_start_propagates_compose_failure(self) -> None:
        """Do not report ready when Compose itself fails after preparation."""
        result = self.run_post_start(compose_exit=37)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Compose startup: exit 37", result.stderr)
        self.assertEqual((self.root / "compose-invocations.log").read_text(), "up\n")
        self.assertNotIn("Infrastructure containers started", result.stdout)

    def test_preserves_legacy_minio_data_and_blocks_unsafe_start(self) -> None:
        """Moving to a new storage engine must not silently detach existing object data."""
        volume = self.root / "volumes" / "minio"
        volume.mkdir(parents=True)
        marker = volume / "existing-data"
        marker.write_text("preserve me")
        result = self.run_post_start()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Legacy MinIO data found", result.stderr)
        self.assertEqual(marker.read_text(), "preserve me")
        self.assertFalse((self.root / "compose-invocations.log").exists())

    def test_legacy_create_volumes_does_not_weaken_rustfs_permissions(self) -> None:
        """The old full-stack prep must not chmod the new storage bind directory."""
        volume = self.root / "volumes" / "rustfs"
        volume.mkdir(parents=True)
        volume.chmod(0o750)
        result = self.run_make("create-volumes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(stat.S_IMODE(volume.stat().st_mode), 0o750)
