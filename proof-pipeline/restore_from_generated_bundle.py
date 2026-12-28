"""CI-generated git bundle exact ref verification; guest never contacts GitHub."""
import argparse,hashlib,json,pathlib,re,subprocess

def require(ok):
    if not ok:raise ValueError("Exact guest source restore gate failed")

def run(*args):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=180).stdout.strip()

def main():
    p=argparse.ArgumentParser();p.add_argument('--bundle',required=True);p.add_argument('--out',required=True);a=p.parse_args();root=pathlib.Path(a.bundle);dest=pathlib.Path(a.out)
    manifest=json.loads((root/'source-manifest.json').read_text());bundle=root/'private-source.bundle'
    require(hashlib.sha256(bundle.read_bytes()).hexdigest()==manifest['bundle_sha256'])
    require(set(manifest['refs'])=={'product','proof','harness'} and not dest.exists())
    dest.mkdir(mode=0o700)
    for name,ref in manifest['refs'].items():
        require(set(ref)=={'ref','commit','tree'} and ref['ref']==f'private-artifact-{name}' and re.fullmatch('[0-9a-f]{40}',ref['commit']) and re.fullmatch('[0-9a-f]{40}',ref['tree']))
        d=dest/name;run('git','clone','--quiet','--branch',ref['ref'],str(bundle),str(d));run('git','-C',str(d),'remote','remove','origin')
        require(run('git','-C',str(d),'rev-parse','HEAD')==ref['commit'] and run('git','-C',str(d),'rev-parse','HEAD^{tree}')==ref['tree'] and run('git','-C',str(d),'status','--porcelain')=='')
    print('Exact reviewed private product/harness commit trees restored from CI-generated payload.')
if __name__=='__main__':main()
