"""Independent, owner-armed expiry cleanup. No Terraform state or runner dependency."""
import os
import time
from datetime import datetime, timezone

REGION="ca-central-1"
RUN="code647aws"
PREFIX=f"rag-test-{RUN}"


def require(ok,message):
    if not ok: raise RuntimeError(message)


def tags_of(item):
    return {t["Key"]:t["Value"] for t in item.get("Tags",[])}


def match(item,tags):
    actual=tags_of(item)
    return all(actual.get(k)==v for k,v in tags.items())


def inventory(ec2,tags):
    filters=[{"Name":f"tag:{k}","Values":[v]} for k,v in tags.items()]
    def pages(operation,key,**kwargs):
        # Never mistake a truncated page for absence.
        if ec2.can_paginate(operation):
            return [x for page in ec2.get_paginator(operation).paginate(**kwargs) for x in page[key]]
        reply=getattr(ec2,operation)(**kwargs)
        require(not reply.get("NextToken"),f"{operation} inventory truncated")
        return reply[key]
    instances=[i for res in pages("describe_instances","Reservations",Filters=filters) for i in res["Instances"]]
    out={"instances":[i for i in instances if i["State"]["Name"]!="terminated"]}
    for op,key,label in [
        ("describe_volumes","Volumes","volumes"),
        ("describe_vpcs","Vpcs","vpcs"),
        ("describe_subnets","Subnets","subnets"),
        ("describe_internet_gateways","InternetGateways","gateways"),
        ("describe_route_tables","RouteTables","routes"),
        ("describe_security_groups","SecurityGroups","groups"),
        ("describe_key_pairs","KeyPairs","keys"),
    ]:
        out[label]=pages(op,key,Filters=filters)
    require(all(match(i,tags) for rows in out.values() for i in rows),"Unexpected inventory tag mismatch")
    return out


def native_schedule_present(scheduler):
    def present(fn,**kwargs):
        try: return fn(**kwargs)
        except Exception as e:
            if getattr(e,"response",{}).get("Error",{}).get("Code")=="ResourceNotFoundException": return None
            raise
    return present(scheduler.get_schedule_group,Name=PREFIX),present(scheduler.get_schedule,Name="terminate-instance",GroupName=PREFIX)


def verify_empty(ec2,scheduler,tags):
    items=inventory(ec2,tags)
    group,schedule=native_schedule_present(scheduler)
    counts={k:len(v) for k,v in items.items()}
    counts.update(native_schedule_group=bool(group),native_schedule=bool(schedule))
    return counts


def cleanup(ec2,scheduler,tags,sleep=time.sleep):
    items=inventory(ec2,tags)
    require(not items["keys"],"Unexpected tagged key in no-SSH proof; owner review")
    # Compute first, scoped to exact run tags and approved instance type.
    ids=[]
    for i in items["instances"]:
        require(i["InstanceType"]=="m6a.4xlarge","Unexpected instance type in proof inventory; stop for owner")
        ids.append(i["InstanceId"])
    if ids:
        ec2.terminate_instances(InstanceIds=ids)
        for _ in range(30):
            if not inventory(ec2,tags)["instances"]: break
            sleep(5)
        else: raise RuntimeError("Instance termination incomplete; retry independently")
    items=inventory(ec2,tags)
    require(not items["instances"],"Instance remained")
    for _ in range(12):
        items=inventory(ec2,tags)
        if all(v["State"]=="available" for v in items["volumes"]): break
        sleep(5)
    else: raise RuntimeError("Tagged volume still attached; retry")
    for v in items["volumes"]:
        require(v["Size"]==150 and v["Encrypted"] and v["VolumeType"]=="gp3","Unexpected tagged volume; owner review")
        ec2.delete_volume(VolumeId=v["VolumeId"])
    # Never delete network if an unrelated resource is attached to the VPC.
    # Only AWS-created default security group, main route table, and default ACL
    # may be untagged. Deleting the exact dedicated VPC removes these defaults.
    run_vpc_ids={v["VpcId"] for v in items["vpcs"]}
    for label,idfield in (("subnets","VpcId"),("routes","VpcId"),("groups","VpcId")):
        require(all(row[idfield] in run_vpc_ids for row in items[label]),"Tagged resource outside run VPC")
    for vpc in items["vpcs"]:
        vid=vpc["VpcId"]
        filters=[{"Name":"vpc-id","Values":[vid]}]
        enis=ec2.describe_network_interfaces(Filters=filters)
        require(not enis.get("NextToken") and not enis["NetworkInterfaces"],"VPC has remaining ENIs")
        subnets=ec2.describe_subnets(Filters=filters)
        require(not subnets.get("NextToken") and all(match(x,tags) for x in subnets["Subnets"]),"VPC contains foreign subnet")
        groups=ec2.describe_security_groups(Filters=filters)
        require(not groups.get("NextToken") and all(match(x,tags) or x["GroupName"]=="default" for x in groups["SecurityGroups"]),"VPC contains foreign group")
        routes=ec2.describe_route_tables(Filters=filters)
        require(not routes.get("NextToken") and all(match(x,tags) or any(a.get("Main") for a in x["Associations"]) for x in routes["RouteTables"]),"VPC contains foreign route table")
        acls=ec2.describe_network_acls(Filters=filters)
        require(not acls.get("NextToken") and all(x["IsDefault"] for x in acls["NetworkAcls"]),"VPC contains foreign network ACL")
        gateways=ec2.describe_internet_gateways(Filters=[{"Name":"attachment.vpc-id","Values":[vid]}])
        require(not gateways.get("NextToken") and all(match(x,tags) for x in gateways["InternetGateways"]),"VPC contains foreign gateway")
    subnet_ids={x["SubnetId"] for x in items["subnets"]}
    for rt in items["routes"]:
        for association in rt.get("Associations",[]):
            require(not association.get("Main") and association.get("SubnetId") in subnet_ids,"Unexpected route association; owner review")
            ec2.disassociate_route_table(AssociationId=association["RouteTableAssociationId"])
        ec2.delete_route_table(RouteTableId=rt["RouteTableId"])
    for sg in items["groups"]:
        require(sg["GroupName"]==PREFIX,"Unknown tagged security group")
        ec2.delete_security_group(GroupId=sg["GroupId"])
    for sub in items["subnets"]:
        ec2.delete_subnet(SubnetId=sub["SubnetId"])
    for gw in items["gateways"]:
        for attachment in gw.get("Attachments",[]):
            require(attachment["VpcId"] in run_vpc_ids,"Foreign internet gateway attachment")
            ec2.detach_internet_gateway(InternetGatewayId=gw["InternetGatewayId"],VpcId=attachment["VpcId"])
        ec2.delete_internet_gateway(InternetGatewayId=gw["InternetGatewayId"])
    for vpc in items["vpcs"]: ec2.delete_vpc(VpcId=vpc["VpcId"])
    group,schedule=native_schedule_present(scheduler)
    if schedule:
        require(schedule["GroupName"]==PREFIX and schedule["Name"]=="terminate-instance","Unexpected native schedule")
        scheduler.delete_schedule(GroupName=PREFIX,Name="terminate-instance")
    if group:
        require(group["Name"]==PREFIX,"Unexpected native schedule group")
        scheduler.delete_schedule_group(Name=PREFIX)
    for _ in range(24):
        counts=verify_empty(ec2,scheduler,tags)
        if not any(counts.values()): return counts
        sleep(5)
    raise RuntimeError("Cleanup verification still reports resources; independent retry needed")


def execute(event,clients,env,now,sleep=time.sleep):
    account=env["APPROVED_ACCOUNT_ID"]
    require(event.get("run_id")==RUN and event.get("mode") in {"verify","cleanup"},"Unauthorized cleanup input")
    require(clients["sts"].get_caller_identity()["Account"]==account,"Wrong cleanup account")
    expiry=env["EXPIRY_UTC"]
    cutoff=datetime.fromisoformat(env["CLEANUP_NOT_BEFORE_UTC"])
    end=datetime.fromisoformat(expiry)
    require(cutoff<end and (end-cutoff).total_seconds()<=1800,"Unexpected TTL configuration")
    expected={"Project":"rag-modulo","Purpose":"ephemeral-test","RunId":RUN,"ExpiresAt":expiry,"ManagedBy":"terraform"}
    if event["mode"]=="verify":
        counts=verify_empty(clients["ec2"],clients["scheduler"],expected)
        return {"account_verified":True,"run_id":RUN,"mode":"verify","counts":counts,"empty":not any(counts.values())}
    require(now>=cutoff,"Too early for independent cleanup; no writes")
    counts=cleanup(clients["ec2"],clients["scheduler"],expected,sleep)
    return {"account_verified":True,"run_id":RUN,"mode":"cleanup","counts":counts,"empty":True}


def lambda_handler(event,context):
    import boto3
    clients={name:boto3.client(name,region_name=REGION) for name in ("ec2","scheduler","sts")}
    result=execute(event,clients,os.environ,datetime.now(timezone.utc))
    print(result)
    return result
