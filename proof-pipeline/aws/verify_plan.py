"""Fail-closed inspection of exact saved Terraform JSON; do not print private plan."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

EXPECTED = {
 "aws_vpc.test":"aws_vpc", "aws_subnet.test":"aws_subnet", "aws_internet_gateway.test":"aws_internet_gateway",
 "aws_route_table.test":"aws_route_table", "aws_route.internet":"aws_route",
 "aws_route_table_association.test":"aws_route_table_association", "aws_security_group.test":"aws_security_group",
 "aws_vpc_security_group_egress_rule.http":"aws_vpc_security_group_egress_rule",
 "aws_vpc_security_group_egress_rule.https":"aws_vpc_security_group_egress_rule",
 "aws_instance.test":"aws_instance",
 "aws_scheduler_schedule_group.expiry":"aws_scheduler_schedule_group",
 "aws_scheduler_schedule.expiry":"aws_scheduler_schedule",
}
RUN="code647aws"; PREFIX=f"rag-test-{RUN}"


def require(condition,message):
    if not condition:raise ValueError(message)


def verify(plan,expected,now):
    end=datetime.fromisoformat(expected["expires_at"])
    require(60*60 <= (end-now).total_seconds() <= 3*3600,"Lease already too short or >3h")
    require(plan.get("errored") is False and plan.get("applyable") is True,"Plan not applyable or errored")
    changes=plan["resource_changes"]
    resources={r["address"]:r for r in changes if r["mode"]=="managed"}
    require(sum(r["mode"]=="managed" for r in changes)==len(EXPECTED) and len(resources)==len(EXPECTED) and set(resources)==set(EXPECTED),"Unexpected resource count/address")
    after={}
    for addr,kind in EXPECTED.items():
        r=resources[addr]; ch=r["change"]
        require(r["type"]==kind and ch["actions"]==["create"] and ch.get("before") is None,f"Unexpected action for {addr}")
        after[addr]=ch["after"]
    variables=plan["variables"]
    keys={"account_id","region","run_id","cloud_init_b64","expires_at","ubuntu_ami_id","disk_size_gb","instance_type"}
    require(set(variables)==keys,"Unexpected plan variables")
    for k,v in expected.items(): require(variables[k]["value"]==v,f"Unexpected {k}")
    tags={"Project":"rag-modulo","Purpose":"ephemeral-test","RunId":RUN,"ExpiresAt":expected["expires_at"],"ManagedBy":"terraform"}
    taggable=set(EXPECTED)-{"aws_route.internet","aws_route_table_association.test","aws_scheduler_schedule.expiry"}
    for addr in taggable:
        v=after[addr]; observed=v.get("tags_all",v.get("tags",{}))
        require(all(observed.get(k)==v for k,v in tags.items()),f"Missing fixed tags on {addr}")
    vm=after["aws_instance.test"]
    require(vm["ami"]==expected["ubuntu_ami_id"] and vm["instance_type"]=="m6a.4xlarge","Wrong image/type")
    require(vm["associate_public_ip_address"] is True and vm.get("iam_instance_profile") == "rag-code647aws-guest" and vm.get("key_name") in {None,""},"Unexpected IP/profile/key")
    require(vm.get("user_data_base64")==expected["cloud_init_b64"],"Actual planned cloud-init differs")
    require(vm["instance_initiated_shutdown_behavior"]=="terminate" and vm["disable_api_termination"] is False,"Termination unsafe")
    require(vm["ebs_optimized"] is True and vm["monitoring"] is False,"Unexpected compute flags")
    require(not vm.get("ebs_block_device") and not vm.get("ephemeral_block_device") and not vm.get("spot_instance_request"),"Unexpected extra disk or Spot")
    disk=vm["root_block_device"]
    require(len(disk)==1 and all(disk[0].get(k)==v for k,v in {"volume_size":150,"volume_type":"gp3","encrypted":True,"delete_on_termination":True,"iops":3000,"throughput":125}.items()),"Root volume is not exactly encrypted/delete-on-termination")
    require(all(vm["volume_tags"].get(k)==v for k,v in tags.items()),"Missing atomic volume tags")
    md=vm["metadata_options"]
    require(len(md)==1 and md[0]["http_tokens"]=="required" and md[0]["http_put_response_hop_limit"]==1 and md[0]["instance_metadata_tags"]=="disabled","IMDSv2 unsafe")
    require(after["aws_vpc.test"]["cidr_block"]=="10.79.0.0/24" and after["aws_subnet.test"]["cidr_block"]=="10.79.0.0/26" and after["aws_subnet.test"]["map_public_ip_on_launch"] is False,"Unexpected network")
    sg=after["aws_security_group.test"]
    require(not sg.get("ingress") and not sg.get("egress"),"Unexpected inline security group rules")
    for addr,port,cidr in [
       ("aws_vpc_security_group_egress_rule.http",80,"0.0.0.0/0"),
       ("aws_vpc_security_group_egress_rule.https",443,"0.0.0.0/0"),
    ]:
        rule=after[addr]
        require(rule["ip_protocol"]=="tcp" and rule["from_port"]==port and rule["to_port"]==port and rule["cidr_ipv4"]==cidr and not rule.get("cidr_ipv6") and not rule.get("referenced_security_group_id"),"Unexpected network rule")
    schedule=after["aws_scheduler_schedule.expiry"]
    require(schedule["name"]=="terminate-instance" and schedule["group_name"]==PREFIX and schedule["schedule_expression"]==f'at({expected["expires_at"][:-1]})' and schedule["schedule_expression_timezone"]=="UTC" and schedule["state"]=="ENABLED" and schedule["action_after_completion"]=="DELETE","Invalid native expiry schedule")
    target=schedule["target"]
    require(len(target)==1 and target[0]["arn"]=="arn:aws:scheduler:::aws-sdk:ec2:terminateInstances" and target[0]["role_arn"]==f'arn:aws:iam::{expected["account_id"]}:role/rag-modulo/{PREFIX}-expiry',"Unexpected expiry target or role")
    return {"resources":len(resources),"compute":"one m6a.4xlarge 16 vCPU / 64 GiB","disk":"150 GiB encrypted gp3, delete-on-termination","network":"no inbound rules (outbound public IP only)","lease":expected["expires_at"],"region":"ca-central-1","status":"verified plan, no apply"}


def main():
    p=argparse.ArgumentParser();p.add_argument("--plan-json",required=True);p.add_argument("--tfvars",required=True);a=p.parse_args()
    try:
        expected=json.loads(Path(a.tfvars).read_text())
        summary=verify(json.loads(Path(a.plan_json).read_text()),expected,datetime.now(timezone.utc))
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise SystemExit("Plan verification failed: "+str(exc)) from None
    print(json.dumps(summary,indent=2))
if __name__=="__main__":main()
