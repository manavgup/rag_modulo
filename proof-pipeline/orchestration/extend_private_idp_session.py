"""After a genuinely issued short session expires, extend only the disposable
local Keycloak realm lifespan for the approved long acceptance run.

No public host or application-auth bypass allowed. Credentials remain protected
in the existing private local generated admin file; never print bearer values.
"""
import argparse,json,pathlib,socket,urllib.request,urllib.parse,time
from guest_contract import GateError,check
from expiry_controller import NoRedirect
BASE="http://idp.rag-proof.test:8180"
def verify_loopback():
    addresses={x[4][0] for x in socket.getaddrinfo("idp.rag-proof.test",8180,type=socket.SOCK_STREAM)}
    check(addresses=={"127.0.0.1"},"Private host must resolve only to 127.0.0.1")
def perform(admin,expired,until):
    verify_loopback()
    # Authenticate via genuine Keycloak admin API on the disposable IdP only.
    check(expired and until>time.time() and until-time.time()<=3*3600,"Approved active deadline required")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def call(method,path,body=None,token=None,form=False):
        headers={"Accept":"application/json"}
        if token:headers["Authorization"]="Bearer "+token
        data=None
        if body is not None:
            data=urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
            headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
        req=urllib.request.Request(BASE+path,method=method,data=data,headers=headers)
        with opener.open(req,timeout=15) as res:
            raw=res.read();return json.loads(raw) if raw else None
    check(admin["username"]=="private-proof-admin","Wrong disposable IdP administrator")
    auth=call("POST","/realms/master/protocol/openid-connect/token",{"grant_type":"password","client_id":"admin-cli","username":admin["username"],"password":admin["password"]},form=True)["access_token"]
    realm=call("GET","/admin/realms/rag-proof",token=auth)
    check(realm["realm"]=="rag-proof" and realm["accessTokenLifespan"]==120,"Unexpected realm or lifespan; no arbitrary changes")
    # Actual long token must cover the approved app test deadline, not add lease.
    realm["accessTokenLifespan"]=min(10800,max(300,int(until-time.time())+120))
    call("PUT","/admin/realms/rag-proof",realm,token=auth)
    verify=call("GET","/admin/realms/rag-proof",token=auth)
    check(verify["accessTokenLifespan"]==realm["accessTokenLifespan"],"Long lifespan not verified")
    print("Disposable genuine IdP lifespan updated; actual fresh app login required.")
def private(path):
    p=pathlib.Path(path);check(p.is_file() and not p.is_symlink() and (p.stat().st_mode&0o077)==0,"Private input required")
    return json.loads(p.read_text())
def main():
    p=argparse.ArgumentParser();p.add_argument("--admin",required=True);p.add_argument("--expired",required=True);p.add_argument("--deadline-epoch",type=float,required=True);a=p.parse_args()
    try:
        import base64
        token=private(a.expired)["token"];part=token.split(".")[1];claims=json.loads(base64.urlsafe_b64decode(part+"="*((-len(part))%4)))
        check(claims["iss"]=="rag-modulo" and claims["exp"]<time.time(),"Genuine previous short session must expire before extension")
        perform(private(a.admin),True,a.deadline_epoch)
    except Exception:
        raise SystemExit("PRIVATE_IDP_EXTENSION_BLOCKED: prerequisites or actual local IdP verification failed") from None
if __name__=="__main__":main()
