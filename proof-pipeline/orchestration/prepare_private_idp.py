"""Render a private pinned Keycloak realm and staging Compose overlay.

Only generates local files. No container launch, login or network. Use a
disposable test identity, not a personal or company account. The actual IdP
image digest must be independently resolved and approved by operator.
"""
from __future__ import annotations
import argparse,json,os,pathlib,re,secrets,stat
from guest_contract import GateError, check, secure_dir, write_private

ISSUER="http://idp.rag-proof.test:8180/realms/rag-proof"
ORIGIN="http://localhost:3000"
def generate(state,digest):
    state=secure_dir(state)
    check(re.fullmatch("[0-9a-f]{64}",digest) is not None,"Pinned Keycloak digest required")
    # Real test login with app client authorization code flow; random local
    # dedicated credentials kept outside the evidence directory.
    password=secrets.token_urlsafe(32);secret=secrets.token_urlsafe(40)
    admin_password=secrets.token_urlsafe(40)
    user="rag-proof-user";email="rag-proof@example.com"
    realm={
        "realm":"rag-proof","enabled":True,"sslRequired":"none",
        "accessTokenLifespan":120,"ssoSessionIdleTimeout":10800,"ssoSessionMaxLifespan":10800,
        "loginWithEmailAllowed":True,"registrationAllowed":False,
        "resetPasswordAllowed":False,"bruteForceProtected":True,
        "clients":[{"clientId":"rag-proof-app","name":"Private RAG proof","enabled":True,
                   "protocol":"openid-connect","publicClient":False,"secret":secret,
                   "standardFlowEnabled":True,"directAccessGrantsEnabled":False,
                   "serviceAccountsEnabled":False,"implicitFlowEnabled":False,
                   "redirectUris":[ORIGIN+"/api/auth/callback"],"webOrigins":[ORIGIN]}],
        "users":[{"username":user,"enabled":True,"email":email,"emailVerified":True,
                  "firstName":"RAG","lastName":"Proof","credentials":[{"type":"password","value":password,"temporary":False}]}],
    }
    write_private(state/"realm-rag-proof.json",realm)
    write_private(state/"idp-login.private.json",{"username":user,"email":email,"password":password,"issuer":ISSUER})
    write_private(state/"idp-admin.private.json",{"username":"private-proof-admin","password":admin_password})
    # Runbook operator mounts this file only into approved disposable IdP and
    # adjusts container filesystem permissions for a read-only import. The
    # generated Compose never publishes non-loopback services.
    compose={"services":{"idp":{"image":"quay.io/keycloak/keycloak@sha256:"+digest,
        "command":["start-dev","--import-realm","--http-port=8180","--hostname=http://idp.rag-proof.test:8180","--hostname-strict=true"],
        "ports":["127.0.0.1:8180:8180"],
        "environment":{"KC_BOOTSTRAP_ADMIN_USERNAME":"private-proof-admin","KC_BOOTSTRAP_ADMIN_PASSWORD":admin_password},
        "volumes":[str(state/"realm-rag-proof.json")+":/opt/keycloak/data/import/realm.json:ro"],
        "networks":{"app-network":{"aliases":["idp.rag-proof.test"]}},"restart":"no"},
        "backend":{"environment":{"OIDC_DISCOVERY_ENDPOINT":ISSUER+"/.well-known/openid-configuration",
          "OIDC_AUTH_URL":ISSUER+"/protocol/openid-connect/auth",
          "OIDC_TOKEN_URL":ISSUER+"/protocol/openid-connect/token",
          "OIDC_USERINFO_ENDPOINT":ISSUER+"/protocol/openid-connect/userinfo",
          "IBM_CLIENT_ID":"rag-proof-app","IBM_CLIENT_SECRET":secret,
          "FRONTEND_URL":ORIGIN,"SKIP_AUTH":"false","TESTING":"false","DEVELOPMENT_MODE":"false","E2E_MODE":"false","RAG_SMOKE_FIXTURE":"0"},
          "command":["uvicorn","main:app","--host","0.0.0.0","--port","8000","--no-access-log"]}}}
    # JSON is valid Compose YAML. Private values intentionally not sent to
    # stdout or evidence. Long session lifespan must be configured via the
    # real IdP's approved local admin after the short actual session expires.
    write_private(state/"idp.override.private.json",compose)
    env={
        "OIDC_DISCOVERY_ENDPOINT":ISSUER+"/.well-known/openid-configuration",
        "OIDC_AUTH_URL":ISSUER+"/protocol/openid-connect/auth",
        "OIDC_TOKEN_URL":ISSUER+"/protocol/openid-connect/token",
        "OIDC_USERINFO_ENDPOINT":ISSUER+"/protocol/openid-connect/userinfo",
        "IBM_CLIENT_ID":"rag-proof-app","IBM_CLIENT_SECRET":secret,
    }
    fd=os.open(state/"idp.private.env",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w") as f:
        for k,v in env.items():f.write(k+"="+v+"\n")
    print("Private realm and Compose inputs generated. Actual pinned IdP and genuine login NOT run.")
    return compose
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--state-dir",required=True);p.add_argument("--keycloak-digest",required=True);a=p.parse_args()
    try:generate(a.state_dir,a.keycloak_digest)
    except (GateError,OSError,ValueError,KeyError):raise SystemExit("IDP_PREP_BLOCKED: invalid/private input or existing file") from None
