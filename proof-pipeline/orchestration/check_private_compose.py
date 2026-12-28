"""Strict check of real rendered Compose config, never print its secret fields."""
import json,sys,re
from guest_contract import GateError,check
EXPECTED_PUBLISHED={"postgres":{("127.0.0.1","5432",5432)},"minio":{("127.0.0.1","9001",9001)},"milvus-standalone":{("127.0.0.1","19530",19530)},"mlflow-server":{("127.0.0.1","5001",5000)},"backend":{("127.0.0.1","8000",8000)},"frontend":{("127.0.0.1","3000",8080)},"idp":{("127.0.0.1","8180",8180)}}
def verify(cfg,idp_digest):
    services=cfg["services"]
    for name,s in services.items():
        check(not s.get("privileged") and s.get("network_mode")!="host","Privileged/host-network service forbidden")
        ports=s.get("ports",[])
        after={(x.get("host_ip"),str(x.get("published")),int(x.get("target"))) for x in ports}
        check(after==EXPECTED_PUBLISHED.get(name,set()),"Unexpected exposed endpoint")
    check(set(EXPECTED_PUBLISHED)<=set(services),"Missing required service")
    auth=services["backend"]["environment"]
    check(all(str(auth.get(key,"")).lower()=="false" for key in ("SKIP_AUTH","TESTING","DEVELOPMENT_MODE","E2E_MODE")) and str(auth.get("RAG_SMOKE_FIXTURE"))=="0","Bypass flags not explicitly disabled")
    check(auth["COLLECTIONDB_NAME"]=="rag_proof_oidc647" and auth["COLLECTIONDB_HOST"]=="postgres","Unexpected DB")
    check(all(not auth.get(x) for x in ("WATSONX_APIKEY","WATSONX_INSTANCE_ID","OPENAI_API_KEY","ANTHROPIC_API_KEY")),"Paid model credentials present")
    check(auth["EMBEDDING_MODEL"]=="Qwen/Qwen3-Embedding-0.6B" and str(auth["EMBEDDING_DIM"])=="1024" and auth["EMBEDDING_BASE_URL"]=="http://embedding-server:8080/v1","Embedding mismatch")
    check(str(auth["ENABLE_DOCLING"]).lower()=="true" and str(auth["USE_DOCLING_CHUNKER"]).lower()=="true" and str(auth["DOCLING_FALLBACK_ENABLED"]).lower()=="false","Docling policy mismatch")
    check(auth["OIDC_DISCOVERY_ENDPOINT"]=="http://idp.rag-proof.test:8180/realms/rag-proof/.well-known/openid-configuration","Wrong genuine private OIDC issuer")
    check(len(auth["JWT_SECRET_KEY"])>=32 and "dev-secret" not in auth["JWT_SECRET_KEY"],"Weak signing config")
    check(services["idp"]["image"]=="quay.io/keycloak/keycloak@sha256:"+idp_digest,"Unpinned IdP")
    check("--no-access-log" in services["backend"]["command"],"Sensitive callback access logs enabled")
    for name in ("postgres","milvus-etcd","milvus-standalone","mlflow-server"):
        check(re.search(r"@sha256:[0-9a-f]{64}$",services[name]["image"]) is not None,"Unpinned infrastructure image")
    for v in cfg["volumes"].values():
        check(not v.get("driver_opts"),"Host bind-backed data volume forbidden")
    return True
if __name__=="__main__":
    try:
        verify(json.load(sys.stdin),sys.argv[1]);print("Private Compose policy PASS (not runtime proof)")
    except (GateError,ValueError,KeyError,TypeError):
        raise SystemExit("COMPOSE_POLICY_BLOCKED: exact private configuration not verified") from None
