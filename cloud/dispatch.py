"""Launch a detached pipeline on an existing Bohrium task, without secret argv."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import textwrap


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True)
    parser.add_argument("--vault-group", required=True)
    parser.add_argument("--mode", choices=["inspect", "publish"], default="inspect")
    parser.add_argument("--limit-volumes", type=int)
    parser.add_argument("--release", default="20261206-v1")
    parser.add_argument("--bohr", default=shutil.which("bohr"))
    parser.add_argument("--cloud-bohr", default="/trisol/output/.bohr-persist/node/bin/bohr")
    parser.add_argument("--cuda-python", default="/trisol/output/pcb-sft/.venv/bin/python")
    parser.add_argument("--root", default="/trisol/output/pcb-publication")
    parser.add_argument("--commit")
    args = parser.parse_args()
    if not args.bohr:
        parser.error("Specify --bohr or put bohr on PATH")
    repo = Path(__file__).resolve().parents[1]
    commit = args.commit or subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    config = {"commit": commit, "root": args.root, "vault": args.vault_group, "mode": args.mode,
              "limit": args.limit_volumes, "release": args.release, "bohr": args.cloud_bohr,
              "cuda_python": args.cuda_python}
    program = "config = " + repr(config) + "\n" + textwrap.dedent('''
        import fcntl, json, os, subprocess, urllib.request
        from pathlib import Path
        root=Path(config['root']); root.mkdir(mode=0o700,parents=True,exist_ok=True)
        (root/'state').mkdir(mode=0o700,exist_ok=True)
        with (root/'state/launcher.lock').open('a') as lock:
            try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                state=root/'state/launcher.json'
                print(json.dumps({'already_running':True,'state':json.loads(state.read_text()) if state.exists() else None}))
                raise SystemExit(0)
        commit=config['commit']
        if len(commit)!=40 or any(c not in '0123456789abcdef' for c in commit): raise ValueError('Invalid commit')
        script=root/('launcher-'+commit+'.py')
        with urllib.request.urlopen('https://raw.githubusercontent.com/Xiafyjck/pcb-dataset-sdk/'+commit+'/cloud/direct_launcher.py',timeout=90) as response:
            body=response.read()
        compile(body,str(script),'exec'); script.write_bytes(body); script.chmod(0o600)
        env=os.environ.copy()
        env['PATH']=str(Path(config['bohr']).parent)+os.pathsep+env.get('PATH','')
        env['PCB_BOHR']=config['bohr'];env['PCB_WORK_DIR']=str(root)
        env['PCB_CODE_COMMIT']=commit;env['PCB_VAULT_GROUP']=config['vault']
        env['PCB_CUDA_PYTHON']=config['cuda_python'];env['PYTHONDONTWRITEBYTECODE']='1'
        env['PCB_PIPELINE_MODE']=config['mode'];env['PCB_RELEASE_ID']=config['release']
        env.pop('PCB_LIMIT_VOLUMES',None)
        if config['limit'] is not None:env['PCB_LIMIT_VOLUMES']=str(config['limit'])
        logs=root/'logs';logs.mkdir(mode=0o700,exist_ok=True)
        log=logs/(config['mode']+'-'+commit[:12]+'.log')
        with log.open('ab',buffering=0) as output:
            log.chmod(0o600)
            child=subprocess.Popen(['/usr/bin/python3','-u',str(script)],env=env,stdin=subprocess.DEVNULL,
                stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
        print(json.dumps({'pid':child.pid,'log':str(log),'commit':commit,'mode':config['mode'],'limit':config['limit']}))
    ''')
    result = subprocess.run([args.bohr, "trisol", "train", "exec", args.job, "--", "python3", "-c", program])
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
