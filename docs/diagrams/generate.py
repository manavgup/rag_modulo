#!/usr/bin/env python3
"""Regenerate RAG Modulo architecture PNGs.

Requires: graphviz, diagrams
  python3 docs/diagrams/generate.py
"""

from __future__ import annotations

from pathlib import Path

from diagrams import Cluster, Diagram, Edge
from diagrams.aws.compute import EC2
from diagrams.aws.general import InternetAlt1
from diagrams.aws.network import InternetGateway, VPC
from diagrams.aws.storage import SimpleStorageServiceS3
from diagrams.azure.compute import VM
from diagrams.azure.network import NetworkSecurityGroupsClassic, PublicIpAddresses, VirtualNetworks
from diagrams.azure.storage import StorageAccounts
from diagrams.generic.compute import Rack
from diagrams.generic.storage import Storage
from diagrams.onprem.client import Users
from diagrams.onprem.database import PostgreSQL
from diagrams.onprem.monitoring import Grafana
from diagrams.onprem.network import Nginx
from diagrams.programming.framework import React
from diagrams.programming.language import Python

OUT = Path(__file__).resolve().parents[1] / "assets" / "diagrams"
GRAPH = {
    "fontsize": "18",
    "bgcolor": "white",
    "pad": "0.4",
    "splines": "spline",
    "nodesep": "0.45",
    "ranksep": "0.7",
}
NODE = {"fontsize": "12"}


def _diagram(name: str, filename: str, direction: str = "TB") -> Diagram:
    OUT.mkdir(parents=True, exist_ok=True)
    return Diagram(
        name,
        filename=str(OUT / filename),
        show=False,
        direction=direction,
        outformat="png",
        graph_attr={**GRAPH, "rankdir": direction},
        node_attr=NODE,
    )


def system_context() -> None:
    with _diagram("RAG Modulo system context", "system-context"):
        users = Users("Users")
        with Cluster("Clients"):
            ui = React("React UI\n:3000")
            cli = Python("rag-cli")
        api = Python("FastAPI\n:8000")
        with Cluster("Data"):
            pg = PostgreSQL("PostgreSQL")
            milvus = Storage("Milvus")
            files = Storage("File storage")
            objects = Storage("RustFS / S3")
        with Cluster("Models"):
            llm = Rack("OpenAI /\nAnthropic")
            embed = Rack("Embeddings")
        users >> ui >> api
        users >> cli >> api
        api >> pg
        api >> milvus
        api >> files
        milvus >> objects
        api >> llm
        api >> embed


def ingestion() -> None:
    with _diagram("Document ingestion", "ingestion-flow"):
        ui = React("Upload UI")
        api = Python("POST /api/collections\n/{id}/documents")
        store = Storage("Local files")
        parse = Python("Docling /\nchunking")
        embed = Rack("Embeddings")
        milvus = Storage("Milvus")
        pg = PostgreSQL("Document\nstatus")
        ui >> api >> store >> parse >> embed >> milvus
        parse >> Edge(label="timing") >> pg


def cloud_aws() -> None:
    with _diagram("Cloud E2E on AWS", "cloud-aws", direction="LR"):
        gha = Rack("GitHub Actions")
        tfstate = SimpleStorageServiceS3("S3 tfstate")
        with Cluster("ca-central-1"):
            vpc = VPC("VPC 10.80.0.0/24")
            igw = InternetGateway("IGW")
            vm = EC2("Ubuntu VM\nDocker Compose")
        internet = InternetAlt1("Package /\nimage pulls")
        gha >> tfstate
        gha >> Edge(label="SSH tunnel") >> vm
        vpc >> igw >> internet
        vm >> internet


def cloud_azure() -> None:
    with _diagram("Cloud E2E on Azure", "cloud-azure", direction="LR"):
        gha = Rack("GitHub Actions")
        tfstate = StorageAccounts("Blob tfstate")
        with Cluster("canadacentral"):
            vnet = VirtualNetworks("VNet 10.81.0.0/24")
            nsg = NetworkSecurityGroupsClassic("NSG: SSH from runner")
            pip = PublicIpAddresses("Public IP")
            vm = VM("Ubuntu VM\nDocker Compose")
        gha >> tfstate
        gha >> Edge(label="SSH tunnel") >> vm
        vnet >> nsg >> pip >> vm


def local_infra() -> None:
    with _diagram("Local infrastructure", "local-infra"):
        api = Python("Backend")
        ui = Nginx("Frontend :3000")
        pg = PostgreSQL("Postgres :5432")
        milvus = Storage("Milvus :19530")
        objects = Storage("RustFS :9001")
        mlflow = Grafana("MLflow :5001")
        etcd = Storage("etcd")
        ui >> api
        api >> pg
        api >> milvus
        milvus >> etcd
        milvus >> objects
        api >> mlflow


def main() -> None:
    system_context()
    ingestion()
    cloud_aws()
    cloud_azure()
    local_infra()
    print(f"Wrote diagrams to {OUT}")


if __name__ == "__main__":
    main()
