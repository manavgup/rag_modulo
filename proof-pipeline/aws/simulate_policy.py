"""Owner-only live IAM simulation of candidate policy, no resource mutation."""
import argparse
import json
import subprocess
from datetime import datetime,timedelta

from policy_generator import REGION,RUN,DEPLOY_ROLE,CLEANUP_ROLE,EXPIRY_ROLE,PREFIX,GUEST_ROLE


def simulation_cases(account,ami,expiry):
    base=f"arn:aws:ec2:{REGION}:{account}"
    instance=base+":instance/i-0123456789abcdef0"
    volume=base+":volume/vol-0123456789abcdef0"
    foreign=base+":vpc/vpc-0123456789abcdef0"
    deploy=f"arn:aws:iam::{account}:role/rag-modulo/{DEPLOY_ROLE}"
    cleanup=f"arn:aws:iam::{account}:role/rag-modulo/{CLEANUP_ROLE}"
    expiry_role=f"arn:aws:iam::{account}:role/rag-modulo/{EXPIRY_ROLE}"
    guest=f"arn:aws:iam::{account}:role/rag-modulo/{GUEST_ROLE}"
    profile=f"arn:aws:iam::{account}:instance-profile/rag-modulo/{GUEST_ROLE}"
    s3=f"arn:aws:s3:::rag-code647aws-state-{account}/proof/code647aws/"
    tags={"Project":"rag-modulo","Purpose":"ephemeral-test","RunId":RUN,"ExpiresAt":expiry,"ManagedBy":"terraform"}
    valid_time=(datetime.fromisoformat(expiry)-timedelta(hours=1)).isoformat()
    req={"aws:RequestedRegion":REGION,"aws:CurrentTime":valid_time,**{f"aws:RequestTag/{k}":v for k,v in tags.items()}}
    res={"aws:RequestedRegion":REGION,**{f"aws:ResourceTag/{k}":v for k,v in tags.items()}}
    launch={**req,"ec2:InstanceType":"m6a.4xlarge","ec2:MetadataHttpTokens":"required","ec2:InstanceMarketType":"on-demand","ec2:EbsOptimized":"true","ec2:InstanceProfile":profile}
    disk={**req,"ec2:VolumeType":"gp3","ec2:VolumeSize":"150","ec2:VolumeIops":"3000","ec2:VolumeThroughput":"125","ec2:Encrypted":"true"}
    cases=[
     (deploy,"ec2:RunInstances",instance,launch,True),
     (deploy,"ec2:RunInstances",instance,{**launch,"ec2:InstanceType":"m7i.16xlarge"},False),
     (deploy,"ec2:RunInstances",instance,{**launch,"ec2:MetadataHttpTokens":"optional"},False),
     (deploy,"ec2:RunInstances",instance,{**launch,"aws:RequestTag/RunId":"other"},False),
     (deploy,"ec2:RunInstances",instance,{**launch,"aws:RequestedRegion":"us-east-1"},False),
     (deploy,"ec2:RunInstances",instance,{**launch,"aws:CurrentTime":expiry},False),
     (deploy,"ec2:RunInstances",volume,disk,True),
     (deploy,"ec2:RunInstances",volume,{**disk,"ec2:Encrypted":"false"},False),
     (deploy,"ec2:RunInstances",volume,{**disk,"ec2:VolumeSize":"1000"},False),
     (deploy,"ec2:RunInstances",f"arn:aws:ec2:{REGION}::image/{ami}",{**req,"ec2:Owner":"099720109477"},True),
     (deploy,"ec2:RunInstances",f"arn:aws:ec2:{REGION}::image/ami-fffffffffffffffff",{**req,"ec2:Owner":"099720109477"},False),
     (deploy,"ec2:CreateVpc",foreign,req,True),
     (deploy,"ec2:CreateVpc",foreign,{**req,"aws:RequestTag/RunId":"other"},False),
     (deploy,"ec2:DeleteVpc",foreign,{**res,"aws:ResourceTag/RunId":"other"},False),
     (deploy,"iam:PassRole",expiry_role,{"iam:PassedToService":"scheduler.amazonaws.com"},True),
     (deploy,"iam:PassRole",expiry_role,{"iam:PassedToService":"ec2.amazonaws.com"},False),
     (deploy,"iam:PassRole",guest,{"iam:PassedToService":"ec2.amazonaws.com","aws:CurrentTime":valid_time},True),
     (deploy,"iam:PassRole",guest,{"iam:PassedToService":"lambda.amazonaws.com","aws:CurrentTime":valid_time},False),
     (deploy,"ec2:RunInstances",instance,{**launch,"ec2:InstanceProfile":"arn:aws:iam::000000000000:instance-profile/foreign"},False),
     (deploy,"ec2:CreateKeyPair","*",req,False),
     (deploy,"ec2:AuthorizeSecurityGroupIngress","*",req,False),
     (guest,"s3:GetObject",s3+"payload.tar.gz",{"aws:CurrentTime":valid_time},True),
     (guest,"s3:GetObject",s3+"terraform.tfstate",{"aws:CurrentTime":valid_time},False),
     (guest,"s3:GetObject",s3+"evidence.tar.gz",{"aws:CurrentTime":valid_time},False),
     (guest,"s3:PutObject",s3+"evidence.tar.gz",{"s3:if-none-match":"*","aws:CurrentTime":valid_time},True),
     (guest,"s3:PutObject",s3+"evidence.tar.gz",{"aws:CurrentTime":valid_time},False),
     (guest,"s3:PutObject",s3+"payload.tar.gz",{"s3:if-none-match":"*","aws:CurrentTime":valid_time},False),
     (guest,"ec2:RunInstances",instance,launch,False),
     (guest,"iam:PassRole",guest,{},False),
     (deploy,"iam:CreateRole","*",{},False),
     (deploy,"freetier:UpgradeAccountPlan","*",{},False),
     (deploy,"s3:PutObject",f"arn:aws:s3:::rag-code647aws-state-{account}/proof/code647aws/terraform.tfstate",{},True),
     (deploy,"s3:PutObject",f"arn:aws:s3:::rag-code647aws-state-{account}/unrelated",{},False),
     (cleanup,"ec2:TerminateInstances",instance,res,True),
     (cleanup,"ec2:TerminateInstances",instance,{**res,"aws:ResourceTag/RunId":"other"},False),
     (cleanup,"ec2:RunInstances",instance,launch,False),
     (cleanup,"ec2:CreateTags",instance,req,False),
     (cleanup,"ec2:DeleteVolume",volume,res,True),
     (cleanup,"ec2:DeleteVolume",volume,{**res,"aws:ResourceTag/Project":"other"},False),
     (cleanup,"s3:DeleteBucket",f"arn:aws:s3:::rag-code647aws-state-{account}",{},False),
    ]
    return cases


def context_entries(ctx):
    def kind(k):
        if k=="aws:CurrentTime":return "date"
        if k in {"ec2:EbsOptimized","ec2:Encrypted"}:return "boolean"
        if k in {"ec2:VolumeSize","ec2:VolumeIops","ec2:VolumeThroughput"}:return "numeric"
        return "string"
    return [{"ContextKeyName":k,"ContextKeyValues":[str(v)],"ContextKeyType":kind(k)} for k,v in ctx.items()]


def main():
    p=argparse.ArgumentParser();p.add_argument("--account",required=True);p.add_argument("--ami",required=True);p.add_argument("--expiry",required=True);a=p.parse_args()
    for role,action,res,ctx,allowed in simulation_cases(a.account,a.ami,a.expiry):
        args=["aws","iam","simulate-principal-policy","--policy-source-arn",role,"--action-names",action,"--resource-arns",res,"--output","json"]
        if ctx:args+=["--context-entries",json.dumps(context_entries(ctx))]
        r=subprocess.run(args,text=True,capture_output=True,check=False,timeout=30)
        if r.returncode: raise SystemExit("IAM simulation API failed; stop, no apply")
        rows=json.loads(r.stdout)["EvaluationResults"]
        if not rows or any((row["EvalDecision"]=="allowed")!=allowed for row in rows):
            raise SystemExit(f"IAM simulation unexpected decision for {action}; stop without broadening")
        print(action,"allowed" if allowed else "denied","as expected")
    print("Representative actual IAM simulation controls passed. Not live provisioning permission proof.")
if __name__=="__main__":main()
