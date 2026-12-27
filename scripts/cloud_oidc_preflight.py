#!/usr/bin/env python3
"""Manual claim inspection and read-only cloud preflight. No provisioning commands."""

import base64
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

REPOSITORY = "manavgup/rag_modulo"
REPOSITORY_ID = "796125713"
OWNER_ID = "22166641"
ISSUER = "https://token.actions.githubusercontent.com"
AUDIENCES = {"aws": "sts.amazonaws.com", "azure": "api://AzureADTokenExchange"}
REGION = "ca-central-1"
AZURE_REGION = "canadacentral"
AWS_SIZES = {"m6a.2xlarge", "m6a.4xlarge"}
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
RUN_ID = re.compile(r"[a-z0-9][a-z0-9-]{4,22}[a-z0-9]")


class PreflightError(Exception):
    """A deliberately sanitized failure (never includes provider responses or tokens)."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise PreflightError(message)


def protected_environment(provider: str) -> str:
    require(provider in AUDIENCES, "Unknown provider")
    return f"rag-cloud-smoke-{provider}"


def allowed_subjects(provider: str) -> set[str]:
    target = protected_environment(provider)
    return {
        f"repo:{REPOSITORY}:environment:{target}",
        f"repo:manavgup@{OWNER_ID}/rag_modulo@{REPOSITORY_ID}:environment:{target}",
    }


def validate_context(env: Mapping[str, str]) -> None:
    required = {
        "GITHUB_REPOSITORY": REPOSITORY,
        "GITHUB_REPOSITORY_ID": REPOSITORY_ID,
        "GITHUB_REPOSITORY_OWNER_ID": OWNER_ID,
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
    }
    require(all(env.get(key) == value for key, value in required.items()), "Unauthorized workflow context")
    require(env.get("MODE") in {"claims", "read-only"}, "Unauthorized workflow mode")


def validate_claims(claims: Mapping[str, Any], provider: str, expected_subject: str | None = None) -> str:
    target = protected_environment(provider)
    exact = {
        "iss": ISSUER,
        "aud": AUDIENCES[provider],
        "repository": REPOSITORY,
        "repository_id": REPOSITORY_ID,
        "repository_owner_id": OWNER_ID,
        "ref": "refs/heads/main",
        "event_name": "workflow_dispatch",
        "environment": target,
    }
    require(all(claims.get(key) == value for key, value in exact.items()), "Unexpected protected GitHub claims")
    sub = claims.get("sub")
    require(isinstance(sub, str) and sub in allowed_subjects(provider), "Unexpected subject; stop for review")
    if expected_subject is not None:
        require(
            expected_subject in allowed_subjects(provider) and sub == expected_subject,
            "Subject does not match the measured and configured exact trust",
        )
    return sub


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not forward the runner authorization header to any redirected URL."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def get_claims(provider: str, env: Mapping[str, str]) -> Mapping[str, Any]:
    """Inspect claims from the official TLS endpoint; cloud trust later verifies the signature."""
    try:
        endpoint = urllib.parse.urlsplit(env["ACTIONS_ID_TOKEN_REQUEST_URL"])
        hostname = endpoint.hostname or ""
        require(
            endpoint.scheme == "https"
            and endpoint.port in {None, 443}
            and not endpoint.username
            and not endpoint.password
            and not endpoint.fragment
            and hostname.endswith(".actions.githubusercontent.com"),
            "Unexpected GitHub OIDC endpoint",
        )
        query = urllib.parse.parse_qsl(endpoint.query, keep_blank_values=True)
        require(not any(name == "audience" for name, _ in query), "Unexpected existing audience")
        query.append(("audience", AUDIENCES[provider]))
        url = urllib.parse.urlunsplit(endpoint._replace(query=urllib.parse.urlencode(query)))
        request = urllib.request.Request(
            url, headers={"Authorization": "Bearer " + env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]}
        )
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=15) as response:
            data = json.loads(response.read(64_000))
        token = data["value"]
        parts = token.split(".")
        require(len(parts) == 3 and bool(parts[2]), "Invalid token structure")
        payload = parts[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        require(isinstance(claims, dict), "Unexpected OIDC payload")
        return claims
    except PreflightError:
        raise
    except Exception:
        raise PreflightError("OIDC claim inspection failed; raw token omitted") from None


def config(provider: str, env: Mapping[str, str]) -> None:
    if provider == "aws":
        account = env.get("AWS_ACCOUNT_ID", "")
        require(re.fullmatch(r"[0-9]{12}", account) is not None, "Missing or invalid AWS account ID")
        require(
            env.get("AWS_ROLE_ARN") == f"arn:aws:iam::{account}:role/rag-modulo/rag-oidc-preflight",
            "Unexpected AWS role; read-only role must use the reviewed exact name and account",
        )
    else:
        require(provider == "azure", "Unknown provider")
        for key in ("AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID"):
            require(UUID.fullmatch(env.get(key, "")) is not None, f"Missing or invalid {key}")
        group = env.get("AZURE_TARGET_RESOURCE_GROUP", "")
        require(
            group.startswith("rag-ephemeral-") and RUN_ID.fullmatch(group.removeprefix("rag-ephemeral-")) is not None,
            "Unexpected Azure target group",
        )


def read_json(*args: str) -> Any:
    """Use fixed read-only CLI operations; never print raw responses/errors/account identifiers."""
    try:
        result = subprocess.run(args, check=True, capture_output=True, text=True, timeout=45)
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, OSError, ValueError):
        raise PreflightError("Read-only provider call failed; raw response omitted") from None


def preflight_aws(env: Mapping[str, str]) -> None:
    config("aws", env)
    identity = read_json("aws", "sts", "get-caller-identity", "--region", REGION, "--output", "json")
    account = env["AWS_ACCOUNT_ID"]
    require(
        identity.get("Account") == account
        and re.fullmatch(
            rf"arn:aws:sts::{account}:assumed-role/rag-oidc-preflight/rag-oidc-preflight-[0-9]+",
            identity.get("Arn", ""),
        )
        is not None,
        "AWS identity does not match the configured read-only role",
    )
    offerings = read_json(
        "aws",
        "ec2",
        "describe-instance-type-offerings",
        "--region",
        REGION,
        "--location-type",
        "region",
        "--filters",
        "Name=instance-type,Values=m6a.2xlarge,m6a.4xlarge",
        "--output",
        "json",
    )
    sizes = {
        item["InstanceType"]
        for item in offerings["InstanceTypeOfferings"]
        if item["Location"] == REGION and item["InstanceType"] in AWS_SIZES
    }
    quota = read_json(
        "aws",
        "service-quotas",
        "get-service-quota",
        "--region",
        REGION,
        "--service-code",
        "ec2",
        "--quota-code",
        "L-1216C47A",
        "--output",
        "json",
    )["Quota"]
    limit = quota.get("Value")
    require(
        quota.get("QuotaCode") == "L-1216C47A"
        and quota.get("ServiceCode") == "ec2"
        and type(limit) in (float, int)
        and 0 <= limit < 1_000_000,
        "Unexpected AWS Standard on-demand quota response",
    )
    print("AWS identity: verified exact account and read-only role (identifiers omitted)")
    print("Canada Central regional offerings:", ", ".join(sorted(sizes)) or "none")
    print(f"Standard on-demand vCPU quota limit: {limit:g}")
    require(AWS_SIZES.issubset(sizes) and limit >= 16, "AWS region offerings or quota do not meet 16-vCPU target")
    print("Read-only preflight passed. Quota is total limit, not available usage, plan entitlement or live capacity.")


def preflight_azure(env: Mapping[str, str]) -> None:
    config("azure", env)
    subscription = env["AZURE_SUBSCRIPTION_ID"]
    target = env["AZURE_TARGET_RESOURCE_GROUP"]
    account = read_json("az", "account", "show", "--output", "json", "--only-show-errors")
    require(
        str(account.get("id", "")).lower() == subscription.lower()
        and str(account.get("tenantId", "")).lower() == env["AZURE_TENANT_ID"].lower()
        and str(account.get("user", {}).get("name", "")).lower() == env["AZURE_CLIENT_ID"].lower()
        and account.get("user", {}).get("type") == "servicePrincipal"
        and account.get("state") == "Enabled",
        "Azure identity does not match the configured scoped service principal",
    )
    group = read_json(
        "az",
        "group",
        "show",
        "--name",
        target,
        "--subscription",
        subscription,
        "--output",
        "json",
        "--only-show-errors",
    )
    require(
        str(group.get("id", "")).lower() == f"/subscriptions/{subscription}/resourceGroups/{target}".lower()
        and group.get("location") == AZURE_REGION
        and group.get("tags", {}).get("project") == "rag-modulo"
        and group.get("tags", {}).get("purpose") == "ephemeral-compose-smoke"
        and group.get("tags", {}).get("run_id") == target.removeprefix("rag-ephemeral-"),
        "Unexpected Azure target group, region or ownership tags",
    )
    resources = read_json(
        "az",
        "resource",
        "list",
        "--resource-group",
        target,
        "--subscription",
        subscription,
        "--output",
        "json",
        "--only-show-errors",
    )
    require(resources == [], "Azure target group is not empty, or inventory response invalid")
    print("Azure identity: verified exact subscription, tenant and scoped service principal (identifiers omitted)")
    print("Azure Canada Central: expected tagged target group exists and resource inventory is empty")
    print("Read-only preflight passed; subscription quota and live SKU capacity require separate owner preflight.")


def main(args: list[str], env: Mapping[str, str]) -> None:
    validate_context(env)
    require(len(args) == 2 and args[0] in {"claims", "config", "read-only"}, "Invalid preflight command")
    command, provider = args
    protected_environment(provider)
    if command == "claims":
        expected = env.get("EXPECTED_SUBJECT", "") if env["MODE"] == "read-only" else None
        subject = validate_claims(get_claims(provider, env), provider, expected)
        print("Validated actual GitHub subject:", subject)
        print("Issuer:", ISSUER, "Audience:", AUDIENCES[provider])
        print("Correct repository IDs, main ref, manual event and protected environment; no JWT emitted.")
        print("Claim inspection only: the provider must independently validate the token at login.")
    else:
        require(env["MODE"] == "read-only", "Cloud preflight not permitted in claims mode")
        config(provider, env)
        if command == "config":
            print("Read-only configuration validated (identifiers omitted)")
        elif provider == "aws":
            preflight_aws(env)
        else:
            preflight_azure(env)


if __name__ == "__main__":
    try:
        main(sys.argv[1:], os.environ)
    except PreflightError as error:
        sys.exit(str(error))
    except Exception:
        sys.exit("Unexpected preflight failure; raw provider details omitted")
