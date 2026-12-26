"""Regression coverage for the actual local/CI/E2E S3 bucket entrypoint."""

import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/init-s3-bucket.sh"
BUCKET = "rag-modulo-mlflow"


@pytest.fixture
def aws_stub():
    """Record S3 requests and allow independent failure of each operation."""
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        aws = tmp / "aws"
        aws.write_text(
            f"#!{sys.executable}\n"
            + textwrap.dedent(
                """
                import os
                import sys
                from pathlib import Path

                assert sys.argv[1:4] == ["--endpoint-url", os.environ["S3_ENDPOINT"], "s3api"]
                operation = sys.argv[4]
                if operation in ("create-bucket", "head-bucket"):
                    assert sys.argv[5:] == ["--bucket", os.environ["S3_BUCKET"]]
                if operation == "list-buckets":
                    assert sys.argv[5:] == [
                        "--query", "Buckets[?Name=='" + os.environ["S3_BUCKET"] + "'].Name | [0]",
                        "--output", "text",
                    ]
                with Path(os.environ["S3_LOG"]).open("a") as log:
                    log.write(operation + "\\n")
                if operation == "list-buckets":
                    print(os.environ["S3_LIST_RESULT"])
                sys.exit(int(os.environ.get("EXIT_" + operation.replace("-", "_"), 0)))
                """
            )
        )
        aws.chmod(0o700)
        yield tmp


@pytest.mark.parametrize(
    ("list_result", "overrides", "expected_calls", "expected_exit"),
    [
        ("None", {}, ["list-buckets", "create-bucket", "head-bucket"], 0),
        (BUCKET, {}, ["list-buckets", "head-bucket"], 0),
        ("None", {"EXIT_list_buckets": "17"}, ["list-buckets"], 17),
        ("None", {"EXIT_create_bucket": "18"}, ["list-buckets", "create-bucket"], 18),
        (BUCKET, {"EXIT_head_bucket": "19"}, ["list-buckets", "head-bucket"], 19),
        ("", {}, ["list-buckets"], 1),
        ("unexpected", {}, ["list-buckets"], 1),
    ],
)
def test_s3_bucket_init(aws_stub, list_result, overrides, expected_calls, expected_exit):
    log = aws_stub / "requests"
    result = subprocess.run(
        ["/bin/sh", str(SCRIPT)],
        env={
            **os.environ,
            "PATH": f"{aws_stub}{os.pathsep}{os.environ['PATH']}",
            "S3_LOG": str(log),
            "S3_ENDPOINT": "http://minio:9000",
            "S3_BUCKET": BUCKET,
            "S3_LIST_RESULT": list_result,
            **overrides,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == expected_exit, result.stdout + result.stderr
    assert log.read_text().splitlines() == expected_calls


@pytest.mark.parametrize(
    ("compose_file", "suffix", "bucket"),
    [
        ("docker-compose-infra.yml", "", "rag-modulo-mlflow"),
        ("docker-compose-ci.yml", "-test", "rag-modulo-test"),
        ("docker-compose-e2e.yml", "-e2e", "rag-modulo-e2e"),
    ],
)
def test_compose_uses_shared_init_and_new_volume(compose_file, suffix, bucket):
    compose = yaml.safe_load((ROOT / compose_file).read_text())
    server = compose["services"]["minio" + suffix]
    init = compose["services"]["createbuckets" + suffix]
    volume = "rustfs" + suffix.replace("-", "_") + "_data"
    assert server["image"].startswith("ghcr.io/rustfs/rustfs:1.1.0@sha256:")
    if not suffix:
        assert server["volumes"] == [
            {"type": "volume", "source": volume, "target": "/data", "volume": {"nocopy": True}}
        ]
        assert compose["volumes"][volume]["driver_opts"] == {
            "type": "none",
            "device": "${PWD}/volumes/rustfs",
            "o": "bind",
        }
    else:
        assert server["volumes"] == [f"{volume}:/data"]
        assert not compose["volumes"][volume]
    assert init["image"].startswith("amazon/aws-cli:2.44.8@sha256:")
    assert init["depends_on"]["minio" + suffix]["condition"] == "service_healthy"
    assert init["environment"]["S3_ENDPOINT"] == f"http://minio{suffix}:9000"
    assert init["environment"]["S3_BUCKET"] == bucket
    assert init["environment"]["AWS_ACCESS_KEY_ID"] == server["environment"]["RUSTFS_ACCESS_KEY"]
    assert init["environment"]["AWS_SECRET_ACCESS_KEY"] == server["environment"]["RUSTFS_SECRET_KEY"]
    assert init["entrypoint"] == ["/bin/sh", "/usr/local/bin/init-s3-bucket.sh"]
    assert init["volumes"] == ["./scripts/init-s3-bucket.sh:/usr/local/bin/init-s3-bucket.sh:ro"]


def test_dev_volume_initializer_guards_existing_milvus_metadata(tmp_path):
    compose = yaml.safe_load((ROOT / "docker-compose-infra.yml").read_text())
    services = compose["services"]
    initializer = services["rustfs-volume-init"]
    assert initializer["image"] == services["minio"]["image"]
    assert initializer["user"] == "0:0"
    assert initializer["network_mode"] == "none"
    assert initializer["volumes"] == [
        {"type": "volume", "source": "rustfs_data", "target": "/data", "volume": {"nocopy": True}},
        "etcd_data:/existing-etcd:ro",
        "milvus_data:/existing-milvus:ro",
    ]
    for service in ("minio", "milvus-etcd"):
        assert services[service]["depends_on"]["rustfs-volume-init"]["condition"] == "service_completed_successfully"
    # Metadata cannot be written until the real authenticated bucket creation
    # completes; createbuckets depends on RustFS health, not etcd (no cycle).
    assert services["milvus-etcd"]["depends_on"]["createbuckets"]["condition"] == "service_completed_successfully"
    assert services["createbuckets"]["depends_on"] == {"minio": {"condition": "service_healthy"}}
    assert services["minio"]["depends_on"] == {"rustfs-volume-init": {"condition": "service_completed_successfully"}}
    assert "depends_on" not in initializer

    # Exercise the actual Compose shell entrypoint with safe temporary paths
    # and stubs. No Docker daemon or real ownership modifications.
    for directory in ("data", "existing-etcd", "existing-milvus", "bin"):
        (tmp_path / directory).mkdir()
    script = initializer["entrypoint"][-1].replace("$$", "$")
    for directory in ("data", "existing-etcd", "existing-milvus"):
        script = script.replace(f"/{directory}", str(tmp_path / directory))
    log = tmp_path / "calls"
    for command in ("chown", "chmod", "su"):
        stub = tmp_path / "bin" / command
        stub.write_text(f"#!/bin/sh\necho {command} >> '{log}'\n")
        stub.chmod(0o700)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    marker = tmp_path / "existing-etcd" / "metadata"
    marker.write_text("preserve me")
    result = subprocess.run(
        ["/bin/sh", "-ec", script], env=env, capture_output=True, text=True, check=False, timeout=10
    )
    assert result.returncode != 0
    assert "Existing Milvus metadata" in result.stderr
    assert marker.read_text() == "preserve me"
    assert not log.exists()

    # Existing S3 data must not be chmod/chowned even with existing metadata.
    (tmp_path / "data" / "object").write_text("keep")
    result = subprocess.run(
        ["/bin/sh", "-ec", script], env=env, capture_output=True, text=True, check=False, timeout=10
    )
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == ["su"]
    assert (tmp_path / "data" / "object").read_text() == "keep"

    # Empty fresh paths are the only case in which ownership may be set.
    marker.unlink()
    (tmp_path / "data" / "object").unlink()
    log.unlink()
    result = subprocess.run(
        ["/bin/sh", "-ec", script], env=env, capture_output=True, text=True, check=False, timeout=10
    )
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == ["chown", "chmod", "su"]

    # Failed permission validation on existing data must not be repaired or masked.
    (tmp_path / "data" / "object").write_text("keep")
    log.unlink()
    (tmp_path / "bin" / "su").write_text(f"#!/bin/sh\necho su >> '{log}'\nexit 23\n")
    result = subprocess.run(
        ["/bin/sh", "-ec", script], env=env, capture_output=True, text=True, check=False, timeout=10
    )
    assert result.returncode == 23
    assert log.read_text().splitlines() == ["su"]
    assert (tmp_path / "data" / "object").read_text() == "keep"


@pytest.mark.parametrize("invalid_bucket", ["bad'bucket", "bad bucket", "UPPER", "ab", "-bad", "bad..name", "a" * 64])
def test_invalid_bucket_rejected_before_aws(aws_stub, invalid_bucket):
    log = aws_stub / "requests"
    result = subprocess.run(
        ["/bin/sh", str(SCRIPT)],
        env={
            **os.environ,
            "PATH": f"{aws_stub}{os.pathsep}{os.environ['PATH']}",
            "S3_LOG": str(log),
            "S3_ENDPOINT": "http://minio:9000",
            "S3_BUCKET": invalid_bucket,
            "S3_LIST_RESULT": "None",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode != 0
    assert "Invalid S3 bucket name" in result.stderr
    assert not log.exists()
