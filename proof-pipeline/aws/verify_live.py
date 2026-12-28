"""Read real post-apply AWS API response; fail before application if SG or VM drifted."""
import json,os,subprocess,sys
from pathlib import Path

def aws(*args):
 r=subprocess.run(["aws","--region","ca-central-1","--output","json",*args],text=True,capture_output=True,check=True,timeout=30)
 return json.loads(r.stdout)

def require(ok,msg):
 if not ok: raise RuntimeError(msg)

p=Path(sys.argv[1]); v=json.loads((p/"run.tfvars.json").read_text()); out=json.loads((p/"outputs.json").read_text())
expected_tags={"Project":"rag-modulo","Purpose":"ephemeral-test","RunId":"code647aws","ExpiresAt":v["expires_at"],"ManagedBy":"terraform"}
match=lambda resource:all({x["Key"]:x["Value"] for x in resource.get("Tags",[])}.get(k)==value for k,value in expected_tags.items())
instances=aws("ec2","describe-instances","--filters","Name=tag:RunId,Values=code647aws")
rows=[i for res in instances["Reservations"] for i in res["Instances"] if i["State"]["Name"]!="terminated"]
require(len(rows)==1,"Expected exact single VM")
i=rows[0]
require(match(i) and i["InstanceId"]==out["instance_id"]["value"] and i["InstanceType"]=="m6a.4xlarge" and i["ImageId"]==v["ubuntu_ami_id"] and i["State"]["Name"]=="running","VM identity/size mismatch")
require(i["MetadataOptions"]["HttpTokens"]=="required" and i["MetadataOptions"]["HttpPutResponseHopLimit"]==1 and i.get("IamInstanceProfile",{}).get("Arn")==f"arn:aws:iam::{v['account_id']}:instance-profile/rag-modulo/rag-code647aws-guest" and not i.get("KeyName"),"Unsafe metadata/profile")
require(len(i["BlockDeviceMappings"])==1 and i["BlockDeviceMappings"][0]["Ebs"]["DeleteOnTermination"] and len(i["SecurityGroups"])==1,"Unexpected disk or group")
d=aws("ec2","describe-volumes","--volume-ids",i["BlockDeviceMappings"][0]["Ebs"]["VolumeId"])["Volumes"]
require(len(d)==1 and match(d[0]) and d[0]["Size"]==150 and d[0]["VolumeType"]=="gp3" and d[0]["Encrypted"],"Unsafe disk")
g=aws("ec2","describe-security-groups","--group-ids",i["SecurityGroups"][0]["GroupId"])["SecurityGroups"]
require(len(g)==1 and match(g[0]),"Wrong proof SG")
def rules(perms):
 result=[]
 for perm in perms:
  require(not perm.get("Ipv6Ranges") and not perm.get("PrefixListIds") and not perm.get("UserIdGroupPairs"),"Unexpected security-group rule source")
  result += [(perm["IpProtocol"],perm["FromPort"],perm["ToPort"],network["CidrIp"]) for network in perm["IpRanges"]]
 return sorted(result)
require(rules(g[0]["IpPermissions"])==[],"Unexpected ingress; STOP")
require(rules(g[0]["IpPermissionsEgress"])==[("tcp",80,80,"0.0.0.0/0"),("tcp",443,443,"0.0.0.0/0")],"Unexpected egress")
schedule=aws("scheduler","get-schedule","--group-name","rag-test-code647aws","--name","terminate-instance")
require(schedule["State"]=="ENABLED" and schedule["ScheduleExpression"]==f'at({v["expires_at"][:-1]})' and json.loads(schedule["Target"]["Input"])=={"InstanceIds":[i["InstanceId"]]},"Native termination schedule invalid")
(p/"recorded-ids.json").write_text(json.dumps({"instance_id":i["InstanceId"],"root_volume_id":d[0]["VolumeId"],"vpc_id":i["VpcId"],"security_group_id":i["SecurityGroups"][0]["GroupId"]}))
print("Real cloud readback: one exact VM, encrypted 150 GiB disk, IMDSv2, exact data-only guest profile, zero ingress, native cloud schedule armed.")
