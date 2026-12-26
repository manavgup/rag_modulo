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
