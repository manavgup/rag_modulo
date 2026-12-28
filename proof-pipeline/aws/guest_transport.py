"""Guest's only AWS API: IMDSv2 temporary profile credentials and three exact S3 keys."""
import argparse,datetime as dt,hashlib,hmac,json,os,pathlib,re,ssl,tarfile,urllib.request,urllib.parse
MAX=128*1024*1024; HEX=re.compile('[0-9a-f]{64}'); COMMIT=re.compile('[0-9a-f]{40}')
ROLE='rag-code647aws-guest'; PREFIX='proof/code647aws/'; REGION='ca-central-1'
METADATA='http://169.254.169.254'
def require(ok,msg):
    if not ok: raise ValueError(msg)
def validate(c,now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    require(set(c)=={'bucket','source_commit','payload_sha256','lease_end','work_deadline'},'Unexpected guest config')
    require(re.fullmatch(r'rag-code647aws-state-[0-9]{12}',c['bucket']) and HEX.fullmatch(c['payload_sha256']) and COMMIT.fullmatch(c['source_commit']),'Unexpected guest scope')
    end=dt.datetime.fromisoformat(c['lease_end']);work=dt.datetime.fromisoformat(c['work_deadline'])
    require(0<(work-now).total_seconds()<=9000 and (end-work).total_seconds()==1800 and (end-now).total_seconds()<=10800,'Invalid guest deadline')
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context())).open
def metadata(open_url):
    req=urllib.request.Request(METADATA+'/latest/api/token',method='PUT',headers={'X-aws-ec2-metadata-token-ttl-seconds':'60'})
    with open_url(req,timeout=10) as res:token=res.read(4096).decode()
    require(token and '\n' not in token and '\r' not in token,'Invalid IMDSv2 token')
    req=urllib.request.Request(METADATA+'/latest/meta-data/iam/security-credentials/'+ROLE,headers={'X-aws-ec2-metadata-token':token})
    with open_url(req,timeout=10) as res:creds=json.loads(res.read(65536))
    require(creds.get('Code')=='Success' and all(isinstance(creds.get(k),str) and creds[k] and '\n' not in creds[k] and '\r' not in creds[k] for k in ('AccessKeyId','SecretAccessKey','Token','Expiration')),'Invalid profile credentials')
    require(creds['AccessKeyId'].startswith('ASIA') and dt.datetime.fromisoformat(creds['Expiration'])>dt.datetime.now(dt.timezone.utc),'Temporary profile credentials required')
    return creds
def signed(c,key,method,creds,body=None,now=None):
    require((method,key) in {('GET','payload.tar.gz'),('PUT','evidence.tar.gz'),('PUT','receipt.json')},'Unexpected guest data access')
    now=now or dt.datetime.now(dt.timezone.utc); date=now.strftime('%Y%m%d'); timestamp=now.strftime('%Y%m%dT%H%M%SZ')
    host=f"{c['bucket']}.s3.{REGION}.amazonaws.com"; path='/'+PREFIX+key
    hashed=hashlib.sha256(body or b'').hexdigest()
    h={'host':host,'x-amz-content-sha256':hashed,'x-amz-date':timestamp,'x-amz-security-token':creds['Token']}
    if method=='PUT': h['if-none-match']='*';h['x-amz-server-side-encryption']='AES256'
    names=';'.join(sorted(h)); canonical='\n'.join((method,path,'',''.join(f'{k}:{h[k]}\n' for k in sorted(h)),names,hashed))
    scope=f'{date}/{REGION}/s3/aws4_request'
    sign=lambda k,v:hmac.new(k,v.encode(),hashlib.sha256).digest()
    key_bytes=sign(sign(sign(sign(('AWS4'+creds['SecretAccessKey']).encode(),date),REGION),'s3'),'aws4_request')
    signature=hmac.new(key_bytes,('\n'.join(('AWS4-HMAC-SHA256',timestamp,scope,hashlib.sha256(canonical.encode()).hexdigest()))).encode(),hashlib.sha256).hexdigest()
    h['Authorization']=f"AWS4-HMAC-SHA256 Credential={creds['AccessKeyId']}/{scope}, SignedHeaders={names}, Signature={signature}"
    return urllib.request.Request('https://'+host+path,method=method,data=body,headers=h)
def fetch(c,destination,open_url):
    req=signed(c,'payload.tar.gz','GET',metadata(open_url))
    require(not destination.exists(),'Payload exists; no overwrite')
    partial=destination.with_suffix('.partial');fd=os.open(partial,os.O_WRONLY|os.O_EXCL|os.O_CREAT|os.O_NOFOLLOW,0o600)
    hasher=hashlib.sha256();n=0
    try:
        with os.fdopen(fd,'wb') as out,open_url(req,timeout=90) as res:
            while chunk:=res.read(1024*1024):
                n+=len(chunk);require(n<=MAX,'Payload too large');hasher.update(chunk);out.write(chunk)
        require(n>0 and hasher.hexdigest()==c['payload_sha256'],'Payload SHA mismatch')
        os.link(partial,destination)
    finally:partial.unlink()
def unpack(path,destination):
    require(not destination.exists(),"Destination already exists")
    with tarfile.open(path,"r:gz") as archive:
        members=archive.getmembers();seen=set();size=0
        require(len(members)<=20000,"Archive member count exceeded")
        for item in members:
            p=pathlib.PurePosixPath(item.name)
            require(not p.is_absolute() and ".." not in p.parts and (item.isfile() or item.isdir()),"Unsafe payload member")
            if not p.parts:
                require(item.isdir(),"Invalid archive root");continue
            require(p not in seen,"Duplicate payload member")
            seen.add(p);size+=item.size
            require(size<=512*1024*1024,"Payload expansion exceeded")
        destination.mkdir(mode=0o700)
        for item in members:
            p=pathlib.PurePosixPath(item.name)
            if not p.parts:continue
            target=destination.joinpath(*p.parts)
            if item.isdir():target.mkdir(mode=0o700,parents=True,exist_ok=True);continue
            target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            src=archive.extractfile(item);require(src is not None,"Unreadable payload member")
            with os.fdopen(fd,"wb") as out:
                while True:
                    chunk=src.read(1024*1024)
                    if not chunk:break
                    out.write(chunk)

def publish(c,work,open_url):
    receipt=json.loads((work/'receipt.sanitized.json').read_text())
    require(set(receipt)=={'source_commit','payload_sha256','result','evidence_sha256','evidence_bytes'} and receipt['source_commit']==c['source_commit'] and receipt['payload_sha256']==c['payload_sha256'] and receipt['result'] in {'PASS','FAIL'},'Guest receipt identity mismatch')
    evidence=work/'evidence.sanitized.tar.gz';require(evidence.is_file() and not evidence.is_symlink() and 0<evidence.stat().st_size<=MAX,'Evidence size outside limit')
    blob=evidence.read_bytes();require(len(blob)==receipt['evidence_bytes'] and hashlib.sha256(blob).hexdigest()==receipt['evidence_sha256'],'Evidence digest mismatch')
    for key,body in [('evidence.tar.gz',blob),('receipt.json',json.dumps(receipt,sort_keys=True,separators=(',',':')).encode())]:
        req=signed(c,key,'PUT',metadata(open_url),body)
        with open_url(req,timeout=90) as res:require(res.status==200,'Conditional write not confirmed')
def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['fetch','publish']);p.add_argument('--config',required=True);p.add_argument('--work',required=True);a=p.parse_args()
    try:
        c=json.loads(pathlib.Path(a.config).read_text());validate(c);work=pathlib.Path(a.work);require(work==pathlib.Path('/home/ubuntu/rag-proof-code647'),'Unexpected guest work path')
        if a.mode=='fetch':fetch(c,work/'payload.tar.gz',opener());unpack(work/'payload.tar.gz',work/'source')
        else:publish(c,work,opener())
    except Exception:
        # Never include HTTP request headers or credential exceptions.
        raise SystemExit('Private guest transport failed; inspect sanitized stage status only.') from None
if __name__=='__main__':main()
