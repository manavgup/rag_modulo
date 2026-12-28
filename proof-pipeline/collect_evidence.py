"""Strict private evidence whitelist from reviewed #856 harness; fail-closed on unexpected text secrets."""
import argparse,hashlib,io,json,os,pathlib,re,tarfile
import importlib.util
_spec=importlib.util.spec_from_file_location('rag_annual_contract',pathlib.Path(__file__).with_name('verify_annual_evidence.py'))
_contract=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(_contract)
verify_members=_contract.verify_members
SCREEN=_contract.PNG
TEXT={'browser-results.json','independent-storage-summary.log'}
SECRET=re.compile(
    rb'(?i)(?:-----BEGIN [A-Z ]*'
    rb'PRIVATE KEY-----|\bBearer\s+[A-Za-z0-9_.-]{20,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|"access_token"\s*:\s*"[^" ]+"|"refresh_token"\s*:\s*"[^" ]+")')

def collect(config,work,rc):
    evidence=work/'runtime'/'evidence';members={}
    if evidence.is_dir() and not evidence.is_symlink():
        for f in evidence.iterdir():
            if f.is_file() and not f.is_symlink() and (SCREEN.fullmatch(f.name) or f.name in TEXT):
                if f.stat().st_size>32*1024*1024:raise ValueError('Large evidence file')
                data=f.read_bytes()
                if f.name in TEXT and SECRET.search(data):raise ValueError('Raw credentials refused')
                if f.name.endswith('.png') and not data.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('Screenshot missing PNG signature')
                members[f.name]=data
    # Never fabricate a screenshot. An actual failed exit is evidence only of failure.
    members['guest-exit.json']=json.dumps({'actual_app_exit_code':rc,'source_commit':config['source_commit']},sort_keys=True).encode()
    passed=rc==0
    if passed:
        try:
            manifest=json.loads((work/'source'/'source-manifest.json').read_text())
            provider=os.environ['RAG_CLOUD_PROVIDER']
            verify_members(members,provider,manifest['refs']['product']['commit'],config['source_commit'],True)
        except (ValueError,KeyError,TypeError,OSError):
            # Preserve the genuine process exit code; label this a separate
            # evidence-validation failure, never invent a subprocess failure.
            members['guest-exit.json']=json.dumps({'actual_app_exit_code':rc,'source_commit':config['source_commit'],'evidence_validation':'FAILED'},sort_keys=True).encode()
            passed=False
    if sum(map(len,members.values()))>128*1024*1024:raise ValueError('Large total evidence')
    out=work/'evidence.sanitized.tar.gz'
    with tarfile.open(out,'x:gz') as tar:
        for name,data in sorted(members.items()):
            info=tarfile.TarInfo(name);info.size=len(data);info.mode=0o600;tar.addfile(info,io.BytesIO(data))
    digest=hashlib.sha256(out.read_bytes()).hexdigest()
    receipt={'source_commit':config['source_commit'],'payload_sha256':config['payload_sha256'],'result':'PASS' if passed else 'FAIL','evidence_sha256':digest,'evidence_bytes':out.stat().st_size}
    (work/'receipt.sanitized.json').write_text(json.dumps(receipt,sort_keys=True))
    return receipt

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--work',required=True);p.add_argument('--exit-code',type=int,required=True);a=p.parse_args();return 0 if collect(json.loads(pathlib.Path(a.config).read_text()),pathlib.Path(a.work),a.exit_code)['result']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
