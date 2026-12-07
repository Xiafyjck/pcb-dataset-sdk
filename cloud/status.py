"""Read publication progress without displaying credentials or process argv."""
import argparse
import json
import shutil
import subprocess
import textwrap


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True)
    parser.add_argument("--bohr", default=shutil.which("bohr"))
    parser.add_argument("--root", default="/trisol/output/pcb-publication")
    parser.add_argument("--release", default="20261206-v1")
    args = parser.parse_args()
    if not args.bohr:
        parser.error("Specify --bohr or put bohr on PATH")
    program = "config=" + repr({"root": args.root, "release": args.release}) + "\n" + textwrap.dedent('''
        import json,os,sqlite3
        from pathlib import Path
        root=Path(config['root']);result={}
        state=root/'state/launcher.json'
        if state.exists():
            result['launcher']=json.loads(state.read_text())
            try:os.kill(result['launcher']['pid'],0);result['process_exists']=True
            except ProcessLookupError:result['process_exists']=False
        work=root/'publication'/config['release']
        db=work/'catalog.sqlite'
        if db.exists():
            connection=sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True,timeout=5)
            result['source_states']=dict(connection.execute('select status,count(*) from volumes group by status'))
            result['file_objects']=connection.execute('select count(*) from objects').fetchone()[0]
            result['file_occurrences']=connection.execute('select count(*) from occurrences').fetchone()[0]
            result['source_issues']=connection.execute('select count(*) from issues').fetchone()[0]
            result['recent_sources']=[{'path':json.loads(row[0])['path'],'status':row[1]} for row in connection.execute('select source_json,status from volumes order by rowid desc limit 4')]
            connection.close()
        release=work/'release.json'
        if release.exists():result['last_exported_release']=json.loads(release.read_text())
        retry=work/'retry-state.json'
        if retry.exists():result['retry_state']=json.loads(retry.read_text())
        logs=sorted((root/'logs').glob('*.log'),key=lambda p:p.stat().st_mtime)
        if logs:
            with logs[-1].open('rb') as stream:
                stream.seek(max(0,logs[-1].stat().st_size-32768));tail=stream.read().decode(errors='replace')
            result['log']=str(logs[-1])
            result['recent_events']=[line for line in tail.splitlines() if line.startswith('{"event":')][-8:]
        print(json.dumps(result,ensure_ascii=False))
    ''')
    result = subprocess.run([args.bohr, "trisol", "train", "exec", args.job, "--", "python3", "-c", program],
                            capture_output=True, text=True)
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
    for line in result.stdout.splitlines():
        if line.startswith("{"):
            print(json.dumps(json.loads(line), ensure_ascii=False, indent=2))
            return
    raise RuntimeError("No status document returned")


if __name__ == "__main__":
    main()
