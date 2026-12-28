"""Exact captured resource ID checks; not-found only for documented code, never 403."""
import json,re,subprocess,sys
from pathlib import Path

def read(command,not_found):
 r=subprocess.run(["aws","--region","ca-central-1","--output","json",*command],capture_output=True,text=True,timeout=45)
 if r.returncode:
  if re.search(r"\("+re.escape(not_found)+r"\)",r.stderr): return None
  raise RuntimeError("Exact-ID inventory denied or failed")
 return json.loads(r.stdout)

ids=json.loads(Path(sys.argv[1]).read_text())
i=read(["ec2","describe-instances","--instance-ids",ids["instance_id"]],"InvalidInstanceID.NotFound")
assert i is None or all(x["State"]["Name"]=="terminated" for r in i["Reservations"] for x in r["Instances"])
assert read(["ec2","describe-volumes","--volume-ids",ids["root_volume_id"]],"InvalidVolume.NotFound") is None
assert read(["ec2","describe-vpcs","--vpc-ids",ids["vpc_id"]],"InvalidVpcID.NotFound") is None
assert read(["ec2","describe-security-groups","--group-ids",ids["security_group_id"]],"InvalidGroup.NotFound") is None
print("Exact recorded VM terminated and volume, VPC and SG absent.")
