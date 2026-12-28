#!/usr/bin/env python3
"""Generate exact proof-only IAM trust/policies; no cloud calls."""
import argparse
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

REGION = "ca-central-1"
RUN = "code647aws"
PREFIX = f"rag-test-{RUN}"
CONTROL = "rag-code647aws-control"
FUNCTION = "rag-code647aws-expiry-cleanup"
DEPLOY_ROLE = "rag-code647aws-deploy"
EXPIRY_ROLE = f"{PREFIX}-expiry"
CLEANUP_ROLE = "rag-code647aws-cleanup"
INVOKE_ROLE = "rag-code647aws-invoke"
GUEST_ROLE = "rag-code647aws-guest"
ENV = "rag-cloud-codeonly-aws-647"
READS = ["DescribeAvailabilityZones","DescribeImages","DescribeInstanceTypes","DescribeInstanceTypeOfferings",
         "DescribeInstances","DescribeCapacityReservations","DescribeInstanceAttribute","DescribeInstanceCreditSpecifications","DescribeVolumes",
         "DescribeVolumeAttribute","DescribeVpcs","DescribeVpcAttribute","DescribeSubnets","DescribeInternetGateways",
         "DescribeRouteTables","DescribeSecurityGroups","DescribeSecurityGroupRules","DescribeKeyPairs","DescribeTags",
         "DescribeNetworkInterfaces","DescribeNetworkAcls"]
DELETES = {
    "TerminateInstances": ["instance"],
    "DeleteVolume": ["volume"],
    "DeleteSubnet": ["subnet"],
    "DeleteInternetGateway": ["internet-gateway"],
    "DetachInternetGateway": ["internet-gateway","vpc"],
    "DeleteRouteTable": ["route-table"],
    "DeleteRoute": ["route-table"],
    "DisassociateRouteTable": ["route-table","subnet"],
    "DeleteSecurityGroup": ["security-group"],
    "RevokeSecurityGroupIngress": ["security-group"],
    "RevokeSecurityGroupEgress": ["security-group"],
    "DeleteVpc": ["vpc"],
}
CREATES = {
    "CreateVpc":"vpc", "CreateSubnet":"subnet", "CreateInternetGateway":"internet-gateway",
    "CreateRouteTable":"route-table", "CreateSecurityGroup":"security-group",
    "AuthorizeSecurityGroupEgress":"security-group-rule",
}
PARENT_CREATES = {"CreateSubnet":"vpc","CreateRouteTable":"vpc","CreateSecurityGroup":"vpc",
                  "AuthorizeSecurityGroupIngress":"security-group","AuthorizeSecurityGroupEgress":"security-group"}
MODIFIES = {"ModifyVpcAttribute":["vpc"],"ModifySubnetAttribute":["subnet"],
            "AttachInternetGateway":["internet-gateway","vpc"],"CreateRoute":["route-table"],
            "AssociateRouteTable":["route-table","subnet"],}


def statement(actions, resources, cond=None, effect="Allow"):
    entry={"Effect":effect,"Action":actions,"Resource":resources}
    if cond: entry["Condition"]=cond
    return entry


def policy(*entries):
    return {"Version":"2012-10-17","Statement":list(entries)}


def strict(policy_doc):
    """Prevent optional future policies from granting unrelated action categories."""
    allowed=sorted({a for item in policy_doc["Statement"] if item["Effect"]=="Allow"
                    for a in (item["Action"] if isinstance(item["Action"],list) else [item["Action"]])})
    return policy({"Effect":"Deny","NotAction":allowed,"Resource":"*"},*policy_doc["Statement"])


def service_trust(service, condition=None):
    item={"Effect":"Allow","Principal":{"Service":service},"Action":"sts:AssumeRole"}
    if condition:item["Condition"]=condition
    return policy(item)


def require(ok, message):
    if not ok: raise ValueError(message)

def scoped_policies(account, ami, snapshot, expiry, subject, repository, repository_id):
    require(re.fullmatch(r"[0-9]{12}",account), "Invalid AWS account")
    require(re.fullmatch(r"ami-[0-9a-f]{17}",ami), "Invalid AMI")
    require(re.fullmatch(r"snap-[0-9a-f]{17}",snapshot), "Invalid snapshot")
    require(re.fullmatch(r"manavgup/[A-Za-z0-9_.-]+",repository), "Unexpected repository owner")
    if repository=="manavgup/rag_modulo":require(repository_id=="796125713", "Unexpected public repository ID")
    require(re.fullmatch(r"[1-9][0-9]*",repository_id), "Invalid repository ID")
    allowed={f"repo:{repository}:environment:{ENV}",f"repo:manavgup@22166641/{repository.split('/')[1]}@{repository_id}:environment:{ENV}"}
    require(subject in allowed, "Measure exact protected deploy-environment subject first")
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",expiry), "Exact UTC lease required")
    cutoff=(datetime.fromisoformat(expiry)-timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    arn=lambda t:f"arn:aws:ec2:{REGION}:{account}:{t}/*"
    bucket=f"rag-code647aws-state-{account}"
    s3=f"arn:aws:s3:::{bucket}"
    prefix="proof/code647aws/"
    group=f"arn:aws:scheduler:{REGION}:{account}:schedule-group/{PREFIX}"
    schedule=f"arn:aws:scheduler:{REGION}:{account}:schedule/{PREFIX}/terminate-instance"
    control_group=f"arn:aws:scheduler:{REGION}:{account}:schedule-group/{CONTROL}"
    function=f"arn:aws:lambda:{REGION}:{account}:function:{FUNCTION}"
    expiry_role=f"arn:aws:iam::{account}:role/rag-modulo/{EXPIRY_ROLE}"
    guest_role=f"arn:aws:iam::{account}:role/rag-modulo/{GUEST_ROLE}"
    guest_profile=f"arn:aws:iam::{account}:instance-profile/rag-modulo/{GUEST_ROLE}"
    tags={"Project":"rag-modulo","Purpose":"ephemeral-test","RunId":RUN,"ExpiresAt":expiry,"ManagedBy":"terraform"}
    req={f"aws:RequestTag/{k}":v for k,v in tags.items()}
    res={f"aws:ResourceTag/{k}":v for k,v in tags.items()}
    region={"aws:RequestedRegion":REGION}
    def regional(match=None):
        return {"StringEquals":dict(region,**(match or {}))}
    def creation(match=None):
        return {**regional(match),"DateLessThan":{"aws:CurrentTime":cutoff}}
    def grouped_action_map(mapping, condition, date_bound=False):
        # EC2 evaluates a resource-specific action only against resource types
        # applicable to it. Group only the explicit allowlist and tagged run types.
        return [statement([f"ec2:{a}" for a in mapping],
                          [arn(t) for t in sorted({t for types in mapping.values() for t in types})],
                          (creation if date_bound else regional)(condition))]
    ec2_reads=statement([f"ec2:{a}" for a in READS],"*",regional())
    delete_actions=grouped_action_map(DELETES,res)
    network_actions=[statement(f"ec2:{action}",arn(kind),creation(req))
                     for action,kind in CREATES.items()]
    network_actions += [statement(f"ec2:{action}",arn(kind),creation(res))
                        for action,kind in PARENT_CREATES.items()]
    network_actions += grouped_action_map(MODIFIES,res,date_bound=True)
    create_actions=[]
    create_actions += [
        statement("ec2:RunInstances",arn("instance"),{"StringEquals":{**region,**req,
            "ec2:InstanceType":"m6a.4xlarge","ec2:MetadataHttpTokens":"required","ec2:InstanceMarketType":"on-demand","ec2:InstanceProfile":guest_profile},
            "Bool":{"ec2:EbsOptimized":"true"},"DateLessThan":{"aws:CurrentTime":cutoff}}),
        statement("ec2:RunInstances",arn("volume"),{"StringEquals":{**region,**req,"ec2:VolumeType":"gp3"},
            "NumericEquals":{"ec2:VolumeSize":150,"ec2:VolumeIops":3000,"ec2:VolumeThroughput":125},
            "Bool":{"ec2:Encrypted":"true"},"DateLessThan":{"aws:CurrentTime":cutoff}}),
        statement("ec2:RunInstances",f"arn:aws:ec2:{REGION}::image/{ami}",creation({"ec2:Owner":"099720109477"})),
        statement("ec2:RunInstances",f"arn:aws:ec2:{REGION}::snapshot/{snapshot}",creation()),
        statement("ec2:RunInstances",[arn("subnet"),arn("security-group")],creation(res)),
        # RunInstances' generated ephemeral ENI is not tagged by Terraform's instance
        # resource. No standalone ENI creation allowed; separate checks require tagged
        # subnet/SG, approved AMI and tagged instance and EBS resources.
        statement("ec2:RunInstances",arn("network-interface"),creation()),
        statement("ec2:CreateTags",[arn(t) for t in sorted(set(CREATES.values())|{"instance","volume"})],
            {"StringEquals":{"ec2:CreateAction":list(CREATES)+["RunInstances"],**region,**req},
             "StringEqualsIfExists":{"aws:RequestTag/Name":PREFIX},
             "ForAllValues:StringEquals":{"aws:TagKeys":[*tags,"Name"]},"DateLessThan":{"aws:CurrentTime":cutoff}}),
    ]
    # S3 exact object path only; state deletion is an owner retirement task.
    state=[statement(["s3:GetBucketLocation","s3:GetBucketPublicAccessBlock","s3:GetEncryptionConfiguration","s3:GetBucketVersioning","s3:GetBucketPolicyStatus"],s3),
           statement("s3:ListBucket",s3,{"StringLike":{"s3:prefix":[prefix.rstrip("/"),prefix,prefix+"*"]}}),
           statement(["s3:GetObject","s3:PutObject"],[f"{s3}/{prefix}terraform.tfstate",f"{s3}/{prefix}terraform.tfstate.tflock"]),
           statement("s3:DeleteObject",f"{s3}/{prefix}terraform.tfstate.tflock")]
    scheduler=[statement(["scheduler:CreateScheduleGroup","scheduler:TagResource"],group,creation(req)),
               statement(["scheduler:GetScheduleGroup","scheduler:DeleteScheduleGroup","scheduler:ListTagsForResource"],group,regional()),
               statement("scheduler:CreateSchedule",schedule,creation()),
               statement(["scheduler:GetSchedule","scheduler:DeleteSchedule"],schedule,regional()),
               statement("scheduler:GetScheduleGroup",control_group,regional()),
               statement("scheduler:GetSchedule",[f"arn:aws:scheduler:{REGION}:{account}:schedule/{CONTROL}/expire-first",f"arn:aws:scheduler:{REGION}:{account}:schedule/{CONTROL}/expire-retry"],regional()),
               statement("lambda:GetFunctionConfiguration",function,regional()),
               statement("iam:GetRole",expiry_role),
               statement("iam:PassRole",expiry_role,{"StringEquals":{"iam:PassedToService":"scheduler.amazonaws.com"}})]
    read_preflight=[statement("sts:GetCallerIdentity","*"),ec2_reads,
                    statement("servicequotas:GetServiceQuota",f"arn:aws:servicequotas:{REGION}:{account}:ec2/L-1216C47A",regional()),
                    statement("freetier:GetAccountPlanState","*",{"StringEquals":{"aws:RequestedRegion":"us-east-1"}})]
    # Exact private fixed key for each role; do not let guest read state or its own evidence.
    payload=f"{s3}/{prefix}payload.tar.gz"
    evidence=[f"{s3}/{prefix}evidence.tar.gz",f"{s3}/{prefix}receipt.json"]
    plan_objects=[f"{s3}/{prefix}plan.tfplan",f"{s3}/{prefix}plan-metadata.json"]
    writable=[payload,*plan_objects]
    create_once={"StringEquals":{"s3:if-none-match":"*"},"DateLessThan":{"aws:CurrentTime":cutoff}}
    transport=[
      statement("s3:PutObject",writable,create_once),
      statement("s3:GetObject",[*writable,*evidence]),
      statement("iam:PassRole",guest_role,{"StringEquals":{"iam:PassedToService":"ec2.amazonaws.com"},"DateLessThan":{"aws:CurrentTime":cutoff}}),
      statement("iam:GetInstanceProfile",guest_profile),
      statement(["iam:GetRole","iam:ListRolePolicies","iam:GetRolePolicy","iam:ListAttachedRolePolicies"],[
        guest_role,expiry_role,f"arn:aws:iam::{account}:role/rag-modulo/{DEPLOY_ROLE}",f"arn:aws:iam::{account}:role/rag-modulo/{CLEANUP_ROLE}",f"arn:aws:iam::{account}:role/rag-modulo/{INVOKE_ROLE}"]),
      statement(["iam:GetPolicy","iam:GetPolicyVersion"],[f"arn:aws:iam::{account}:policy/rag-modulo/rag-code647aws-{n}" for n in ("deploy-network-policy","deploy-network-links-policy","deploy-compute-policy","deploy-lifecycle-policy","deploy-transport-policy")]),
      statement("s3:GetBucketPolicy",s3),
      statement("lambda:InvokeFunction",function,regional())]
    guest=strict(policy(statement("s3:GetObject",payload,{"DateLessThan":{"aws:CurrentTime":expiry}}),
      statement("s3:PutObject",evidence,{"StringEquals":{"s3:if-none-match":"*"},"DateLessThan":{"aws:CurrentTime":expiry}})))
    # Separate precisely scoped managed policies (IAM's 6144-char quota each).
    # The temporary role may attach ONLY these version-1 owned policy docs.
    deploy_policies={
        "deploy-network-policy":policy(*network_actions[:8]),
        "deploy-network-links-policy":policy(*network_actions[8:]),
        "deploy-compute-policy":policy(*read_preflight,*create_actions),
        "deploy-lifecycle-policy":policy(*delete_actions,*state,*scheduler),
        "deploy-transport-policy":policy(*transport),
    }
    cleanup=strict(policy(statement("sts:GetCallerIdentity","*"),ec2_reads,*delete_actions,
        statement(["scheduler:GetSchedule","scheduler:DeleteSchedule"],schedule,regional()),
        statement(["scheduler:GetScheduleGroup","scheduler:DeleteScheduleGroup"],group,regional()),
        statement(["logs:CreateLogStream","logs:PutLogEvents"],f"arn:aws:logs:{REGION}:{account}:log-group:/aws/lambda/{FUNCTION}:log-stream:*",regional())))
    expiry_policy=strict(policy(statement("ec2:TerminateInstances",arn("instance"),regional(res))))
    invoke=strict(policy(statement("lambda:InvokeFunction",function,regional())))
    trust=policy({"Effect":"Allow","Principal":{"Federated":f"arn:aws:iam::{account}:oidc-provider/token.actions.githubusercontent.com"},
                  "Action":"sts:AssumeRoleWithWebIdentity","Condition":{"StringEquals":{
                      "token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
                      "token.actions.githubusercontent.com:sub":subject}}})
    scheduler_trust=lambda g:service_trust("scheduler.amazonaws.com",{"StringEquals":{"aws:SourceAccount":account},"ArnEquals":{"aws:SourceArn":g}})
    docs={
        "deploy-trust":trust,**deploy_policies,
        "expiry-trust":scheduler_trust(group),"expiry-policy":expiry_policy,
        "cleanup-trust":service_trust("lambda.amazonaws.com"),"cleanup-policy":cleanup,
        "invoke-trust":scheduler_trust(control_group),"invoke-policy":invoke,
        "guest-trust":service_trust("ec2.amazonaws.com"),"guest-policy":guest,
        "bucket-policy":policy({"Effect":"Deny","Principal":"*","Action":"s3:*","Resource":[s3,s3+"/*"],
                               "Condition":{"Bool":{"aws:SecureTransport":"false"}}},
           {"Effect":"Deny","Principal":"*","Action":"s3:PutObject","Resource":[*writable,*evidence],"Condition":{"Null":{"s3:if-none-match":"true"}}},
           {"Effect":"Deny","Principal":"*","Action":"s3:PutObject","Resource":[*writable,*evidence],"Condition":{"StringNotEquals":{"s3:if-none-match":"*"}}}),
    }
    for key,doc in docs.items():
        if key.endswith("-policy") and key!="bucket-policy":
            length=len(json.dumps(doc,separators=(",",":")))
            require(length<=(6144 if key.startswith("deploy-") else 10240), f"{key} policy exceeds IAM inline aggregate limit: {length}")
    return docs


def main():
    p=argparse.ArgumentParser();p.add_argument("--account",required=True);p.add_argument("--ami",required=True)
    p.add_argument("--snapshot",required=True);p.add_argument("--expiry",required=True)
    p.add_argument("--subject",required=True);p.add_argument("--repository",required=True);p.add_argument("--repository-id",required=True);p.add_argument("--directory",required=True)
    a=p.parse_args();out=Path(a.directory);out.mkdir(mode=0o700,parents=True,exist_ok=True)
    for key,doc in scoped_policies(a.account,a.ami,a.snapshot,a.expiry,a.subject,a.repository,a.repository_id).items():
        (out/f"{key}.json").write_text(json.dumps(doc,separators=(",",":"))+"\n")
        print(key,len((out/f"{key}.json").read_text()))
if __name__=="__main__": main()
