"""Render complete .epro2 states with the official Linux client; original bytes are preserved."""
import hashlib,json,os,pwd,shutil,subprocess,time,io,re,zipfile
from pathlib import Path
from PIL import Image, ImageStat
from pcbdata.native import NativeProject

import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--client-config',required=True,help='JSON: executable, prefix[], client_package_version, official_distribution_sha256')
parser.add_argument('--sources-dir',required=True,help='Directory of original .epro2 projects')
parser.add_argument('--work-dir',required=True,help='New private directory accessible to the EDA user')
parser.add_argument('--out-dir',required=True,help='New private render result directory')
parser.add_argument('--worker-user',help='Owner for staging files when CLI prefix runs as another local user')
args=parser.parse_args()
root=Path(args.out_dir).resolve()
work=Path(args.work_dir).resolve()
for path in (root,work):
 if path.exists() and any(path.iterdir()):raise FileExistsError(f'Refusing to mix a render with existing files: {path}')
root.mkdir(parents=True,mode=0o700,exist_ok=True)
h=json.loads(Path(args.client_config).read_text())
if not re.fullmatch(r'[0-9a-f]{64}',h['official_distribution_sha256']):raise ValueError('Invalid distribution SHA-256')
prefix=h.get('prefix',[])+[h['executable']]
worker=pwd.getpwnam(args.worker_user) if args.worker_user else pwd.getpwuid(os.getuid())
source_root=Path(args.sources_dir).resolve()
if not list(source_root.glob('*.epro2')):raise ValueError('No source projects')
capture=Path(__file__).with_name('capture.js').read_text()
entries=[];states=[]

def directory(path):
 path.mkdir(parents=True,exist_ok=True,mode=0o700);path.chmod(0o700);os.chown(path,worker.pw_uid,worker.pw_gid)
 return path

def write(path,text):
 path.write_text(text);path.chmod(0o600);os.chown(path,worker.pw_uid,worker.pw_gid)

def progress(phase,**fields):
 data={'phase':phase,'images':len(entries),'states':len(states),**fields}
 temporary=root/'progress.tmp';temporary.write_text(json.dumps(data));temporary.replace(root/'progress.json')
 print(json.dumps(data),flush=True)

def cli(args,label):
 target=root/'logs'/label;target.parent.mkdir(exist_ok=True)
 with target.with_suffix('.stdout').open('w') as out,target.with_suffix('.stderr').open('w') as err:
  p=subprocess.run(prefix+args,stdout=out,stderr=err,timeout=150)
 raw=target.with_suffix('.stdout').read_text()
 result=json.loads(raw)
 if p.returncode or not result.get('ok'):raise RuntimeError(f'Official CLI failed {label}: {result.get("error")}')
 return result['value']

def invoke(session,code,args,label):
 script=work/(label+'.js');write(script,code)
 return cli(['invoke','--session',session,'--code-file',str(script),'--args',json.dumps(args,ensure_ascii=False),'--timeout','120000'],label)

directory(work)
try:
 for source in sorted(source_root.glob('*.epro2')):
  digest=hashlib.sha256(source.read_bytes()).hexdigest()
  stage=directory(work/digest)
  for name in ('input','imported','images'):directory(stage/name)
  original=stage/'input/source.epro2';shutil.copyfile(source,original);original.chmod(0o600);os.chown(original,worker.pw_uid,worker.pw_gid)
  native=NativeProject(source,root/'native'/digest)
  expected={(kind,doc.id):doc for kind in ('schematic','pcb') for doc in native.selected(kind)}
  session=cli(['open','--headless','true'],digest+'-open')['sessionId']
  try:
   progress('importing',source=source.name)
   result=invoke(session,"const f=await eda.sys_FileSystem.readFileFromFileSystem(__CLI__.args.source);if(!f)throw new Error('No source');const p=await eda.sys_FileManager.importProjectByProjectFile(f,'JLCEDA Pro',undefined,{operation:'Offline Client Local Path',folderPath:__CLI__.args.folder});if(!p||!p.uuid)throw new Error('Import failed');if(!await eda.dmt_Project.openProject(p.uuid))throw new Error('Open failed');if(!await eda.dmt_Project.waitForReady(p.uuid,60000))throw new Error('Tree not ready');return {timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,project:p,schematics:await eda.dmt_Schematic.getAllSchematicPagesInfo(),pcbs:await eda.dmt_Pcb.getAllPcbsInfo()};",{'source':str(original),'folder':str(stage/'imported')},digest+'-import')
   if h.get('timezone') and result['timezone']!=h['timezone']:raise RuntimeError('Renderer timezone differs from configured timezone')
   actual={(kind,doc['uuid']) for kind,key in [('schematic','schematics'),('pcb','pcbs')] for doc in result[key]}
   if actual!=set(expected):raise RuntimeError('Official project tree differs from source document inventory')
   project=result['project']['uuid']
   for (kind,doc_id),doc in expected.items():
    progress('rendering',source=source.name,kind=kind,document_id=doc_id)
    source_only_metadata=all(r['header']['type']=='META' for r in doc.data['records'])
    for attempt in range(3):
     out=stage/'images'/(kind+'-'+doc_id+'-attempt-'+str(attempt)+'.png')
     started=time.monotonic()
     receipt=invoke(session,capture,{'projectId':project,'documentId':doc_id,'kind':kind,'output':str(out)},digest+'-'+kind+'-'+doc_id+'-'+str(attempt))
     elapsed=time.monotonic()-started
     if not receipt.get('saved') or not out.is_file():raise RuntimeError('Official image missing')
     raw=out.read_bytes();container_sha=hashlib.sha256(raw).hexdigest();container_member=None
     if receipt['mime']=='application/zip':
      info=receipt['exportInfo']
      with zipfile.ZipFile(io.BytesIO(raw)) as archive:
       names=archive.namelist()
       if len(set(names))!=len(names) or len(names)!=len(info['pages']):raise RuntimeError('Ambiguous official PNG archive')
       mapping={}
       for page in info['pages']:
        pattern=r'^SCH_'+re.escape(info['schematic_name'])+r'_[0-9]+-'+re.escape(page['name'])+r'_[0-9]{4}-[0-9]{2}-[0-9]{2}\.png$'
        matches=[name for name in names if re.fullmatch(pattern,name)]
        if len(matches)!=1:raise RuntimeError('Cannot bind official export member to page UUID')
        mapping[page['uuid']]=matches[0]
       if len(set(mapping.values()))!=len(mapping):raise RuntimeError('Page filename collision')
       container_member=mapping[doc_id];raw=archive.read(container_member)
     elif kind=='schematic' and len(receipt['exportInfo']['pages'])!=1:raise RuntimeError('Unexpected single PNG for multiple pages')
     sha=hashlib.sha256(raw).hexdigest()
     with Image.open(io.BytesIO(raw)) as im:
      im.load()
      if im.format!='PNG' or im.width<1 or im.height<1:raise RuntimeError('Invalid image')
      extrema=im.getextrema();alpha=im.getchannel('A').getextrema() if 'A' in im.getbands() else None
      blank=bool(alpha and alpha[1]==0)
      pixels={'width':im.width,'height':im.height,'mode':im.mode,'extrema':extrema,'alpha_extrema':alpha,'rgb_variance':ImageStat.Stat(im.convert('RGB')).var,'source_only_metadata':source_only_metadata,'transparent_canvas':blank,'attempt':attempt}
     if not blank or source_only_metadata:break
    if blank and not source_only_metadata:
     entries.append({'project_object_id':digest,'kind':kind,'document_id':doc_id,'status':'failed','reason':'Official render remained transparent for a nonempty source after 3 attempts'})
     continue
    assets=root/'images';assets.mkdir(exist_ok=True)
    destination=assets/(sha+'.png')
    if not destination.exists():destination.write_bytes(raw)
    entry={'project_object_id':digest,'kind':kind,'document_id':doc_id,'provider':'official-eda','status':'available','path':'images/'+sha+'.png','sha256':sha,
      'renderer':{'name':'lceda-pro','version':h['client_package_version'],'editor_version':receipt['editorVersion'],'distribution_sha256':h['official_distribution_sha256']},
      'render':{'status':'success','method':receipt['method'],'settings':{'view':'whole-schematic-page' if kind=='schematic' else 'zoomToAllPrimitives','headless':True,'display':h.get('display_description','not recorded'),'schematic_consistency_barrier':kind=='schematic','schematic_width':1600 if kind=='schematic' else None,'font_package':h.get('font_package','not recorded'),'timezone':result['timezone'],'bounds':receipt['bounds'],'layers':receipt.get('layers')},'container_sha256':container_sha,'container_member':container_member,'export_identity':receipt.get('exportInfo'),'runtime_project_id':project,'runtime_document_id':doc_id,'runtime_tab_id':receipt['tabId'],'seconds':elapsed},'pixel_check':pixels}
    entries.append(entry)
    (root/'images.partial.json').write_text(json.dumps({'schema':'pcb-rendered-images/1','images':entries},ensure_ascii=False,indent=2))
   if hashlib.sha256(source.read_bytes()).hexdigest()!=digest:raise RuntimeError('Original source changed')
   states.append({'source':source.name,'project_object_id':digest,'runtime_project_id':project,'document_ids_preserved':True,'schematics':len(result['schematics']),'pcbs':len(result['pcbs'])})
   (root/'states.json').write_text(json.dumps(states,ensure_ascii=False,indent=2))
  finally:
   cli(['session','close','--session',session,'--destroy'],digest+'-close')
 (root/'images.partial.json').replace(root/'images.json')
 progress('complete',image_manifest=str(root/'images.json'))
except BaseException as error:
 progress('failed',error_type=type(error).__name__,error=str(error))
 raise
