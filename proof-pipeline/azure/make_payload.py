"""Private CI only: derive an immutable transport payload automatically from reviewed Git refs.
No local untracked files, browser/session state, cloud credentials, keys or manual uploads.
"""
import argparse,hashlib,io,json,pathlib,re,subprocess,tarfile,tempfile

def require(ok):
    if not ok:raise ValueError("Exact reviewed source gate failed")

def git(repo,*args,raw=False):
    r=subprocess.run(['git','-C',str(repo),*args],capture_output=True,check=True,timeout=120)
    return r.stdout if raw else r.stdout.decode().strip()

# The reviewed private repo holds these exact files under proof-pipeline/.
# Git object reads only; exclude private credentials/reports and arbitrary archive content.
ROOT_FILES={'run-guest-proof.sh','restore_from_generated_bundle.py','collect_evidence.py','verify_annual_evidence.py','runtime-image-pins.json'}
ORCH_FILES={'guest_contract.py','extend_private_idp_session.py','prepare_private_idp.py','capture_authenticated_session.cjs','bootstrap_disposable_vm.sh','build_private_app.sh','run_private_app.sh','run_vm_acceptance.sh','prepare_app_inputs.py','provision_local_provider.py','check_private_compose.py'}
STAGING_FILES={'private-staging.override.yml','check-private-staging-infra.py'}
FILES={*ROOT_FILES,*('orchestration/'+f for f in ORCH_FILES),*('private-staging/'+f for f in STAGING_FILES)}

DRAFT_POLICY='REVIEWED_DRAFT_PROOF_ONLY'
PROOF_REF='refs/heads/proof/code-only-azure-647'

def verify_source(repo,expected_commit,*,public_safe=False,approved_product_commit=None,review_sha=None,proof_ref=None,branch_check=None):
    require(re.fullmatch('[0-9a-f]{40}',expected_commit) and git(repo,'rev-parse','HEAD')==expected_commit)
    manifest=json.loads(git(repo,'show',expected_commit+':proof-pipeline/source-refs.json'))
    require(set(manifest)=={'product','proof','harness'})
    review=None;draft=False
    if approved_product_commit is not None:require(manifest['product']['commit']==approved_product_commit)
    if review_sha is not None:
        raw=git(repo,'show',expected_commit+':proof-pipeline/source-review.json',raw=True)
        require(hashlib.sha256(raw).hexdigest()==review_sha)
        review=json.loads(raw)
        base={'decision':'APPROVED_REVIEWED_SOURCE_ONLY','security_review':'APPROVED','source_refs':manifest,'public_safe':public_safe}
        draft=review=={**base,'source_mode':DRAFT_POLICY,'history_review':'APPROVED_PUBLIC_SAFE'}
        require(review==base or (draft and public_safe and proof_ref==PROOF_REF))
    if public_safe:require(review_sha is not None)
    for name,ref in manifest.items():
        require(set(ref)=={'ref','commit','tree'} and ref['ref']==f'private-artifact-{name}' and re.fullmatch('[0-9a-f]{40}',ref['commit']) and re.fullmatch('[0-9a-f]{40}',ref['tree']))
        require(git(repo,'rev-parse',ref['commit']+'^{tree}')==ref['tree'])
        if public_safe and not draft:
            git(repo,'merge-base','--is-ancestor',ref['commit'],'refs/remotes/origin/main')
        else:
            remote='refs/remotes/origin/'+ref['ref'];require(git(repo,'rev-parse',remote)==ref['commit'])
            if draft and branch_check is not None:require(branch_check(ref['ref'],ref['commit']))
    return manifest

def build(repo,out,expected_commit,*,public_safe=False,approved_product_commit=None,review_sha=None,proof_ref=None):
    manifest=verify_source(repo,expected_commit,public_safe=public_safe,approved_product_commit=approved_product_commit,review_sha=review_sha,proof_ref=proof_ref)
    refs=[]
    for ref in manifest.values():
        local='refs/heads/'+ref['ref'];git(repo,'update-ref',local,ref['commit']);refs.append(local)
    with tempfile.TemporaryDirectory(prefix='rag-proof-build-') as d:
        bundle=pathlib.Path(d)/'private-source.bundle';git(repo,'bundle','create',str(bundle),*refs)
        source=bundle.read_bytes();require(len(source)<100*1024*1024)
        files={f:git(repo,'show',expected_commit+':proof-pipeline/'+('azure/run-guest-proof.sh' if f=='run-guest-proof.sh' else f),raw=True) for f in FILES}
        files['private-source.bundle']=source
        files['source-manifest.json']=json.dumps({'refs':manifest,'bundle_sha256':hashlib.sha256(source).hexdigest()},sort_keys=True,separators=(',',':')).encode()
        with tarfile.open(out,'x:gz') as tar:
            for name,data in sorted(files.items()):
                info=tarfile.TarInfo(name);info.mode=0o600;info.size=len(data);tar.addfile(info,io.BytesIO(data))
    require(out.stat().st_size<=128*1024*1024)
    return hashlib.sha256(out.read_bytes()).hexdigest()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--repo',required=True);p.add_argument('--out',required=True);p.add_argument('--expected-commit',required=True);a=p.parse_args();print('CI-generated payload SHA256:',build(pathlib.Path(a.repo),pathlib.Path(a.out),a.expected_commit))
