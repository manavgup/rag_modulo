"""Minimal standalone deterministic guest checks; never imports cloud provisioning."""
import json,os,pathlib,re,stat,subprocess

ROOT=pathlib.Path(__file__).resolve().parent.parent
class GateError(RuntimeError):pass

def check(ok,message):
    if not ok:raise GateError(message)

def secure_dir(path):
    raw=pathlib.Path(path);p=raw.resolve(strict=True)
    check(raw.is_absolute() and not raw.is_symlink() and p.is_dir() and p.stat().st_uid==os.getuid() and stat.S_IMODE(p.stat().st_mode)==0o700,'Private guest directory required')
    return p

def write_private(path,obj):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as f:json.dump(obj,f,sort_keys=True)

def source(name,path):
    manifest=json.loads((ROOT/'source-manifest.json').read_text());entry=manifest['refs'][name]
    check(set(entry)=={'ref','commit','tree'} and re.fullmatch('[0-9a-f]{40}',entry['commit']) and re.fullmatch('[0-9a-f]{40}',entry['tree']),'Exact approved source receipt unavailable')
    def git(*args):return subprocess.check_output(['git','-C',str(path),*args],text=True,stderr=subprocess.DEVNULL,timeout=30).strip()
    check(git('rev-parse','HEAD')==entry['commit'] and git('rev-parse','HEAD^{tree}')==entry['tree'] and not git('status','--porcelain'),'Exact approved source commit/tree drift')
    return entry

if __name__=='__main__':
    import sys
    try:
        entry=source(sys.argv[1],sys.argv[2]);print(entry['tree'])
    except Exception:raise SystemExit('GUEST_SOURCE_BLOCKED') from None
