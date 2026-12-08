#!/usr/bin/env python3
"""Owner-run activation of the existing restricted SSH key for F27 PROLOC."""
import hashlib,json,os,pathlib,subprocess,tempfile,urllib.request
OLD='41f21d96b470b47bf7200ec2cbd51e351dac10f1b6404a1518ba57de33c90c0e'
NEW='f225e606298c2ab1a0a5cb973f9c1280f6c7a977ca1447df1aae7af2b7f97ce1'
URL='https://raw.githubusercontent.com/13urgent/site/9ca3d3b4fa1158419aa5a22a27a15ae8fe741dde/tools/maintenance/server.py'
TARGET=pathlib.Path('/usr/local/sbin/chronoss-maintenance.py')
BACKUP=pathlib.Path('/root/f27-install/maintenance-before-proloc.py')
KEY='AAAAC3NzaC1lZDI1NTE5AAAAIGRzy5phJgdwFD7ztkxUU2GavY+09K9r1jxtp5Msr18l'
def digest(b):return hashlib.sha256(b).hexdigest()
def install():
 if os.geteuid()!=0:raise ValueError('Utilisez la console root du serveur.')
 if TARGET.is_symlink()or not TARGET.is_file():raise ValueError('Accès de maintenance existant non reconnu. Aucun changement.')
 old=TARGET.read_bytes()
 if digest(old)not in (OLD,NEW):raise ValueError('Version du point de maintenance inconnue. Aucun changement : transmettez ce message.')
 keys=pathlib.Path('/root/.ssh/authorized_keys').read_text()
 expected='restrict,command="/usr/bin/python3 '+str(TARGET)+'" ssh-ed25519 '+KEY
 if not any(line.startswith(expected+' ')or line==expected for line in keys.splitlines()):raise ValueError('Clé restreinte existante non reconnue. Aucun changement.')
 if not pathlib.Path('/opt/f27-proloc/compose.yaml').is_file():raise ValueError('Installez F27 Proloc avant cette activation.')
 with urllib.request.urlopen('https://f27-proloc.13urgent.fr/healthz',timeout=15)as r:
  if json.load(r).get('status')!='ready':raise ValueError('F27 Proloc doit être disponible avant activation.')
 with urllib.request.urlopen(URL,timeout=30)as r:new=r.read(100000)
 if digest(new)!=NEW:raise ValueError('Empreinte invalide. Aucun changement.')
 compile(new,str(TARGET),'exec')
 if digest(old)==OLD:
  BACKUP.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
  if BACKUP.is_symlink():raise ValueError('Chemin de sauvegarde inattendu.')
  if BACKUP.exists()and digest(BACKUP.read_bytes())!=OLD:raise ValueError('Sauvegarde déjà présente différente. Aucun changement.')
  BACKUP.write_bytes(old);BACKUP.chmod(0o600)
  with tempfile.NamedTemporaryFile(dir=TARGET.parent,delete=False)as f:f.write(new);temp=f.name
  os.chmod(temp,0o755);os.chown(temp,0,0);os.replace(temp,TARGET)
 try:
  results={}
  for app in ('proloc','ecmr','tms'):
   env=dict(os.environ,SSH_ORIGINAL_COMMAND='status '+app)
   r=subprocess.run(['/usr/bin/python3',str(TARGET)],env=env,capture_output=True,check=True,timeout=60)
   results[app]=json.loads(r.stdout)
  if results['proloc'].get('services',{}).get('proloc',{}).get('health')!='healthy':raise ValueError('Contrôle Proloc non valide.')
 except Exception:
  if digest(old)==OLD:
   TARGET.write_bytes(old);TARGET.chmod(0o755)
  raise ValueError('Contrôle de maintenance non valide ; version précédente conservée. Transmettez ce message.')from None
 print(json.dumps({'status':'proloc_maintenance_enabled','allowed':['status proloc','diagnose proloc','deploy proloc <sha256>'],'interactive_shell':False,'ssh_keys_changed':False,'application_data_changed':False,'backup':str(BACKUP),'ssh_connection_test_remaining':True},ensure_ascii=False))
if __name__=='__main__':
 try:install()
 except Exception as e:raise SystemExit(str(e))from None
