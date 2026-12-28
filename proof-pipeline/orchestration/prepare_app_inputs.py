"""Prepare the exact disposable VM's app-only private inputs locally.
No external credentials, auth tokens, cloud mutations or network calls.
"""
import argparse,ast,json,os,pathlib,re,secrets,subprocess
from guest_contract import ROOT,GateError,check,secure_dir,write_private,source
def prepare(product,state):
    product=pathlib.Path(product).resolve(strict=True)
    state=secure_dir(state)
    source("product",product)
    pins=json.loads((ROOT/"runtime-image-pins.json").read_text())
    check(pins["platform"]=="linux/amd64" and re.fullmatch("sha256:[0-9a-f]{64}",pins["KEYCLOAK_DIGEST"]),"Exact runtime digest required")
    # Existing guest/Compose interfaces consume the bare hex portion only.
    pins["KEYCLOAK_DIGEST"]=pins["KEYCLOAK_DIGEST"].removeprefix("sha256:")
    for k in ("RAG_POSTGRES_IMAGE","RAG_ETCD_IMAGE","RAG_MILVUS_IMAGE","RAG_MLFLOW_IMAGE"):
        check(re.search("@sha256:[0-9a-f]{64}$",pins[k]) is not None,"Unpinned actual infra image")
    # Generated values contain only URL/Compose-safe hex; keep them private.
    env={"JWT_SECRET_KEY":secrets.token_hex(40),"JWT_ALGORITHM":"HS256",
         "COLLECTIONDB_NAME":"rag_proof_oidc647","COLLECTIONDB_USER":"ragproofuser","COLLECTIONDB_PASS":secrets.token_hex(24),
         "MINIO_ROOT_USER":"ragproofs3","MINIO_ROOT_PASSWORD":secrets.token_hex(24),
         "MLFLOW_TRACKING_USERNAME":"ragproofmlflow","MLFLOW_TRACKING_PASSWORD":secrets.token_hex(24),
         "LOG_LEVEL":"WARNING","SKIP_AUTH":"false","TESTING":"false","DEVELOPMENT_MODE":"false","E2E_MODE":"false","RAG_SMOKE_FIXTURE":"0",
         "RAG_LLM":"Qwen/Qwen3-1.7B","LLM_PROVIDER":"openai","OPENAI_API_KEY":"","ANTHROPIC_API_KEY":"","WATSONX_APIKEY":"","WATSONX_INSTANCE_ID":""}
    fp=state/"staging.private.env";fd=os.open(fp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w") as f:
        for k,v in env.items():f.write(k+"="+v+"\n")
    # Read the exact existing repository test credential for a denied local
    # control only; never use as login or expose the value in output.
    mock_source=ast.parse((product/"backend/core/mock_auth.py").read_text())
    fn=next(node for node in mock_source.body if isinstance(node,ast.FunctionDef) and node.name=="get_mock_token")
    returns=[x.value.value for x in ast.walk(fn) if isinstance(x,ast.Return) and isinstance(x.value,ast.Constant) and isinstance(x.value.value,str)]
    check(len(returns)==1,"Exact known local negative credential unavailable")
    write_private(state/"known-test-credential.private.json",{"token":returns[0]})
    fd=os.open(state/"runtime-pins.env",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w") as f:
        for key in ("KEYCLOAK_DIGEST","RAG_POSTGRES_IMAGE","RAG_ETCD_IMAGE","RAG_MILVUS_IMAGE","RAG_MLFLOW_IMAGE"):f.write(key+"="+pins[key]+"\n")
    print("Exact pinned disposable app inputs prepared with random local-only credentials. No login or deployment.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--product",required=True);p.add_argument("--state-dir",required=True);a=p.parse_args()
    try:prepare(a.product,a.state_dir)
    except (GateError,OSError,ValueError,KeyError,StopIteration,subprocess.SubprocessError):raise SystemExit("APP_INPUTS_BLOCKED") from None
