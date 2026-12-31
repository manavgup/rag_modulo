#!/usr/bin/env python3
"""Render cloud E2E provisioned architecture + post-teardown views via Diagrams/Graphviz.

Reads lifecycle-before.json / lifecycle-after.json produced from terraform show inventory.
On failure, exits non-zero so callers can fall back to the legacy SVG inventory diagram.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Type

# Terraform types we know how to place in the architecture (extend via TYPE_CATEGORIES in JS).
AWS_VPC_TYPES = frozenset(
    {
        "aws_subnet",
        "aws_internet_gateway",
        "aws_route_table",
        "aws_route",
        "aws_route_table_association",
        "aws_nat_gateway",
        "aws_network_interface",
    }
)
AWS_SECURITY_TYPES = frozenset(
    {
        "aws_security_group",
        "aws_vpc_security_group_ingress_rule",
        "aws_vpc_security_group_egress_rule",
        "aws_security_group_rule",
    }
)
AWS_IAM_TYPES = frozenset(
    {
        "aws_key_pair",
        "aws_iam_role",
        "aws_iam_instance_profile",
        "aws_iam_role_policy",
        "aws_iam_role_policy_attachment",
        "tls_private_key",
    }
)
AWS_COMPUTE_TYPES = frozenset({"aws_instance", "aws_launch_template"})
AWS_PUBLIC_IP_TYPES = frozenset({"aws_eip", "aws_eip_association"})

AZURE_VNET_TYPES = frozenset(
    {
        "azurerm_subnet",
        "azurerm_network_interface",
        "azurerm_subnet_network_security_group_association",
        "azurerm_network_interface_security_group_association",
    }
)
AZURE_SECURITY_TYPES = frozenset({"azurerm_network_security_group", "azurerm_network_security_rule"})
AZURE_COMPUTE_TYPES = frozenset(
    {"azurerm_linux_virtual_machine", "azurerm_windows_virtual_machine", "azurerm_virtual_machine"}
)
AZURE_PUBLIC_IP_TYPES = frozenset({"azurerm_public_ip"})
AZURE_IAM_TYPES = frozenset({"azurerm_user_assigned_identity"})


def _truncate(text: str, max_len: int = 22) -> str:
    text = text.replace("\n", " ").strip()
    if len(text) <= max_len:
        return text
    return f"{text[: max_len - 1]}…"


def _node_label(resource: dict[str, Any]) -> str:
    name = resource.get("name") or resource.get("address", "resource")
    type_name = resource.get("type", "")
    short_type = type_name.split("_")[-1] if type_name else "resource"
    return _truncate(f"{name}\n({short_type})")


@dataclass(frozen=True)
class LifecyclePayload:
    before: dict[str, Any] | None
    after: dict[str, Any] | None

    @property
    def provider(self) -> str:
        return str((self.before or self.after or {}).get("provider", "cloud")).lower()

    @property
    def region(self) -> str:
        return str((self.before or self.after or {}).get("region", ""))

    @property
    def run_id(self) -> str:
        return str((self.before or self.after or {}).get("run_id", ""))


def load_payload(before_path: Path | None, after_path: Path | None) -> LifecyclePayload:
    def _read(path: Path | None) -> dict[str, Any] | None:
        if path is None or not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    return LifecyclePayload(before=_read(before_path), after=_read(after_path))


def _resources_by_type(resources: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for resource in resources:
        rtype = str(resource.get("type") or "")
        grouped.setdefault(rtype, []).append(resource)
    return grouped


def _aggregate_label(resources: list[dict[str, Any]], singular: str) -> str:
    if len(resources) == 1:
        return _node_label(resources[0])
    return f"{len(resources)} {singular}"


def _is_clean(after: dict[str, Any] | None) -> bool:
    if not after:
        return False
    if after.get("clean") is True:
        return True
    return (
        after.get("teardown_status") == "verified_clean"
        and (after.get("residual_resources") or {}).get("count", 0) == 0
        and str(after.get("destroy_outcome", "")).lower() == "success"
    )


def render_architecture_png(payload: LifecyclePayload, output_path: Path) -> Path:
    """Render combined before/after architecture PNG; returns path to written file."""
    if not payload.before and not payload.after:
        raise ValueError("No lifecycle JSON available to render")

    if shutil.which("dot") is None:
        raise RuntimeError("graphviz dot binary not found on PATH")

    from diagrams import Diagram  # noqa: PLC0415 — optional heavy import

    provider = payload.provider
    before = payload.before or {}
    after = payload.after
    resources = list(before.get("resources") or [])
    summary = before.get("summary") or {}
    before_total = summary.get("total", len(resources))
    region = payload.region or ("canadacentral" if provider == "azure" else "ca-central-1")
    run_id = payload.run_id
    clean = _is_clean(after)
    tfstate_before = before.get("tfstate") or {}
    tfstate_after = (after or {}).get("tfstate") or {}
    tf_key = tfstate_after.get("per_run_key") or tfstate_before.get("key") or "per-run tfstate"

    title = f"{provider.upper()} E2E · {region}"
    if run_id:
        title += f" · run {run_id}"

    graph_attr = {
        "fontsize": "13",
        "pad": "0.4",
        "nodesep": "0.65",
        "ranksep": "0.9",
        "dpi": "110",
    }
    node_attr = {"fontsize": "11"}

    output_path = output_path.with_suffix(".png")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    stem = str(output_path.with_suffix(""))

    with Diagram(
        title,
        filename=stem,
        show=False,
        direction="LR",
        outformat="png",
        graph_attr=graph_attr,
        node_attr=node_attr,
    ):
        if provider == "aws":
            _render_aws_architecture(resources, before_total, after, clean, tf_key, tfstate_before, tfstate_after)
        elif provider == "azure":
            _render_azure_architecture(resources, before_total, after, clean, tf_key, tfstate_before, tfstate_after)
        else:
            raise ValueError(f"Unsupported provider: {provider}")

    if not output_path.is_file():
        # diagrams writes filename.png from stem
        raise FileNotFoundError(f"Diagrams did not produce {output_path}")

    return output_path


def _render_aws_architecture(
    resources: list[dict[str, Any]],
    before_total: int,
    after: dict[str, Any] | None,
    clean: bool,
    tf_key: str,
    tfstate_before: dict[str, Any],
    tfstate_after: dict[str, Any],
) -> None:
    from diagrams import Cluster, Edge  # noqa: PLC0415
    from diagrams.aws.compute import EC2, EC2ElasticIpAddress
    from diagrams.aws.network import InternetGateway, Nacl, PublicSubnet, RouteTable, VPC
    from diagrams.aws.security import IdentityAndAccessManagementIam, KeyManagementService
    from diagrams.aws.storage import SimpleStorageServiceS3
    from diagrams.generic.blank import Blank

    by_type = _resources_by_type(resources)
    vpc_resources = [r for t, rs in by_type.items() if t in AWS_VPC_TYPES for r in rs]
    security_resources = [r for t, rs in by_type.items() if t in AWS_SECURITY_TYPES for r in rs]
    compute_resources = [r for t, rs in by_type.items() if t in AWS_COMPUTE_TYPES for r in rs]
    iam_resources = [r for t, rs in by_type.items() if t in AWS_IAM_TYPES for r in rs]
    eip_resources = [r for t, rs in by_type.items() if t in AWS_PUBLIC_IP_TYPES for r in rs]

    with Cluster(f"Provisioned ({before_total} resources)"):
        with Cluster("Region"):
            vpc_node = None
            if by_type.get("aws_vpc"):
                vpc_node = VPC(_node_label(by_type["aws_vpc"][0]))
            with Cluster("VPC / networking"):
                net_nodes = []
                if by_type.get("aws_vpc") and vpc_node is None:
                    vpc_node = VPC(_node_label(by_type["aws_vpc"][0]))
                for resource in vpc_resources:
                    cls: Type[Any]
                    if resource["type"] == "aws_subnet":
                        cls = PublicSubnet
                    elif resource["type"] == "aws_internet_gateway":
                        cls = InternetGateway
                    elif resource["type"] in {"aws_route_table", "aws_route", "aws_route_table_association"}:
                        cls = RouteTable
                    else:
                        cls = RouteTable
                    net_nodes.append(cls(_node_label(resource)))
                if vpc_node and net_nodes:
                    for net in net_nodes:
                        vpc_node >> Edge(style="dashed", color="gray") >> net  # type: ignore[operator]

            with Cluster("Security"):
                sec_nodes = [Nacl(_node_label(r)) for r in security_resources] or [Nacl("security groups")]
                if len(sec_nodes) > 3:
                    sec_nodes = [Nacl(_aggregate_label(security_resources, "rules"))]

            compute_nodes = [EC2(_node_label(r)) for r in compute_resources] or [EC2("compute")]
            if len(compute_nodes) > 2:
                compute_nodes = [EC2(_aggregate_label(compute_resources, "instances"))]

            eip_nodes = [EC2ElasticIpAddress(_node_label(r)) for r in eip_resources]

            with Cluster("Identity"):
                iam_nodes = []
                for resource in iam_resources:
                    cls = KeyManagementService if "key" in resource["type"] else IdentityAndAccessManagementIam
                    iam_nodes.append(cls(_node_label(resource)))
                if not iam_nodes:
                    iam_nodes = [IdentityAndAccessManagementIam("iam")]

            for ec2 in compute_nodes:
                for sec in sec_nodes:
                    sec >> Edge(color="darkorange") >> ec2  # type: ignore[operator]
            for eip in eip_nodes:
                eip >> Edge(color="blue") >> compute_nodes[0]  # type: ignore[operator]

            bucket = tfstate_before.get("bucket") or "shared-tfstate"
            tf_backend = SimpleStorageServiceS3(f"tfstate\n{bucket}\n{_truncate(tf_key, 36)}")

    _render_teardown_cluster(
        after,
        clean,
        tf_key,
        tfstate_after,
        shared_backend_factory=lambda label: SimpleStorageServiceS3(label),
        blank_factory=Blank,
    )


def _render_azure_architecture(
    resources: list[dict[str, Any]],
    before_total: int,
    after: dict[str, Any] | None,
    clean: bool,
    tf_key: str,
    tfstate_before: dict[str, Any],
    tfstate_after: dict[str, Any],
) -> None:
    from diagrams import Cluster, Edge  # noqa: PLC0415
    from diagrams.azure.compute import VM
    from diagrams.azure.identity import ManagedIdentities
    from diagrams.azure.network import NetworkInterfaces, NetworkSecurityGroupsClassic, PublicIpAddresses, Subnets, VirtualNetworks
    from diagrams.azure.storage import StorageAccounts
    from diagrams.generic.blank import Blank

    by_type = _resources_by_type(resources)
    vnet_resources = [r for t, rs in by_type.items() if t in AZURE_VNET_TYPES for r in rs]
    security_resources = [r for t, rs in by_type.items() if t in AZURE_SECURITY_TYPES for r in rs]
    compute_resources = [r for t, rs in by_type.items() if t in AZURE_COMPUTE_TYPES for r in rs]
    iam_resources = [r for t, rs in by_type.items() if t in AZURE_IAM_TYPES for r in rs]
    pip_resources = [r for t, rs in by_type.items() if t in AZURE_PUBLIC_IP_TYPES for r in rs]

    with Cluster(f"Provisioned ({before_total} resources)"):
        with Cluster("Region"):
            vnet_node = None
            if by_type.get("azurerm_virtual_network"):
                vnet_node = VirtualNetworks(_node_label(by_type["azurerm_virtual_network"][0]))
            with Cluster("VNet / networking"):
                net_nodes = []
                for resource in vnet_resources:
                    if resource["type"] == "azurerm_subnet":
                        cls: Type[Any] = Subnets
                    elif resource["type"] == "azurerm_network_interface":
                        cls = NetworkInterfaces
                    else:
                        cls = NetworkInterfaces
                    net_nodes.append(cls(_node_label(resource)))
                if vnet_node and net_nodes:
                    for net in net_nodes:
                        vnet_node >> Edge(style="dashed", color="gray") >> net  # type: ignore[operator]

            with Cluster("Security"):
                sec_nodes = [NetworkSecurityGroupsClassic(_node_label(r)) for r in security_resources]
                if not sec_nodes:
                    sec_nodes = [NetworkSecurityGroupsClassic("NSG")]
                elif len(sec_nodes) > 3:
                    sec_nodes = [NetworkSecurityGroupsClassic(_aggregate_label(security_resources, "NSG rules"))]

            compute_nodes = [VM(_node_label(r)) for r in compute_resources] or [VM("compute")]
            pip_nodes = [PublicIpAddresses(_node_label(r)) for r in pip_resources]

            with Cluster("Identity"):
                iam_nodes = [ManagedIdentities(_node_label(r)) for r in iam_resources]
                if not iam_nodes:
                    iam_nodes = [ManagedIdentities("identity")]

            for vm in compute_nodes:
                for sec in sec_nodes:
                    sec >> Edge(color="darkorange") >> vm  # type: ignore[operator]
            for pip in pip_nodes:
                pip >> Edge(color="blue") >> compute_nodes[0]  # type: ignore[operator]
                for nic in [n for n in net_nodes if "nic" in str(n).lower()]:
                    pip >> Edge(style="dotted") >> nic  # type: ignore[operator]

            account = tfstate_before.get("storage_account") or "tfstate storage"
            StorageAccounts(f"tfstate\n{account}\n{_truncate(tf_key, 36)}")

    _render_teardown_cluster(
        after,
        clean,
        tf_key,
        tfstate_after,
        shared_backend_factory=lambda label: StorageAccounts(label),
        blank_factory=Blank,
    )


def _render_teardown_cluster(
    after: dict[str, Any] | None,
    clean: bool,
    tf_key: str,
    tfstate_after: dict[str, Any],
    *,
    shared_backend_factory: Callable[[str], Any],
    blank_factory: Callable[[str], Any],
) -> None:
    from diagrams import Cluster, Edge  # noqa: PLC0415

    residual = (after or {}).get("residual_resources") or {}
    residual_count = int(residual.get("count") or 0)
    tf_deleted = bool(tfstate_after.get("deleted"))
    status = "CLEAN" if clean else "ALERT"
    headline = f"Post-teardown ({status})"

    with Cluster(headline):
        destroyed = blank_factory(f"Ephemeral stack removed\n{residual_count} residuals verified")
        backend = shared_backend_factory("Shared tfstate backend\n(preserved)")
        state_obj = blank_factory(
            "Per-run tfstate\n"
            + ("deleted" if tf_deleted else "NOT deleted")
            + f"\n{_truncate(tf_key, 40)}"
        )
        destroyed >> Edge(style="dashed", color="green" if clean else "red") >> state_obj  # type: ignore[operator]
        state_obj >> Edge(style="dotted", color="blue") >> backend  # type: ignore[operator]


def render_fallback_table(before: dict[str, Any] | None, after: dict[str, Any] | None) -> str:
    """Minimal HTML table fallback when architecture rendering is unavailable."""
    rows: list[str] = []
    if before:
        by_cat = (before.get("summary") or {}).get("by_category") or {}
        for cat, count in sorted(by_cat.items()):
            if count:
                rows.append(f"<tr><td>{cat}</td><td>{count}</td><td>0</td></tr>")
    if not rows:
        rows.append("<tr><td colspan='3'>No inventory captured</td></tr>")
    return (
        "<table class='grid lifecycle-table'><thead><tr><th>Category</th><th>Before</th><th>After</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render cloud E2E lifecycle architecture diagram (PNG).")
    parser.add_argument("--provider", choices=["aws", "azure"], help="Cloud provider (optional if present in JSON)")
    parser.add_argument("--before", type=Path, help="lifecycle-before.json path")
    parser.add_argument("--after", type=Path, help="lifecycle-after.json path")
    parser.add_argument("--output", type=Path, required=True, help="Output PNG path")
    args = parser.parse_args(argv)

    payload = load_payload(args.before, args.after)
    if args.provider and payload.provider not in {args.provider, "cloud", "unknown"}:
        print(f"Provider mismatch: CLI={args.provider} JSON={payload.provider}", file=sys.stderr)
        return 1
    try:
        out = render_architecture_png(payload, args.output)
        print(out)
        return 0
    except Exception as exc:  # noqa: BLE001 — CLI reports any render failure to caller
        print(f"Architecture diagram render failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())