#!/usr/bin/env python3
import hashlib, json, os, pathlib, stat, subprocess, urllib.request, zipfile
ROOT=pathlib.Path('/root/f27-install')
EXPECTED='a6b03006f6c30034421c3460e96441c02df3204254f807db0c423e64a5117996'
if os.geteuid()!=0: raise SystemExit('Cette commande doit être lancée dans votre console root du serveur.')
os.umask(0o077)
ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
for name in ['transport.crt','transport.key']:
 if not (ROOT/name).is_file():raise SystemExit('Fichier manquant : '+str(ROOT/name))
print('1/4 Téléchargement sécurisé...',flush=True)
url='https://raw.githubusercontent.com/13urgent/site/mail-replies/requests/f27-install-20261208.cms'
with urllib.request.urlopen(url,timeout=60)as r: encrypted=r.read(2000001)
if len(encrypted)>2000000:raise SystemExit('Paquet trop volumineux. Installation arrêtée.')
(ROOT/'app.cms').write_bytes(encrypted)
print('2/4 Déchiffrement privé sur votre serveur...',flush=True)
subprocess.run(['openssl','cms','-decrypt','-binary','-inform','DER','-in',str(ROOT/'app.cms'),'-recip',str(ROOT/'transport.crt'),'-inkey',str(ROOT/'transport.key'),'-out',str(ROOT/'app.zip')],check=True)
if hashlib.sha256((ROOT/'app.zip').read_bytes()).hexdigest()!=EXPECTED:raise SystemExit('Empreinte incorrecte. Aucun fichier installé.')
print('3/4 Vérification des fichiers...',flush=True)
stage=ROOT/'release'
with zipfile.ZipFile(ROOT/'app.zip')as z:
 infos=z.infolist();names=[i.filename for i in infos]
 if len(names)!=len(set(names))or sum(i.file_size for i in infos)>20000000:raise SystemExit('Archive incorrecte.')
 for i in infos:
  p=pathlib.PurePosixPath(i.filename)
  if p.is_absolute()or'..'in p.parts or'\\'in i.filename or not i.filename.startswith('F27-PROLOC/')or stat.S_ISLNK(i.external_attr>>16):raise SystemExit('Chemin incorrect dans le paquet.')
 manifest=json.loads(z.read('F27-PROLOC/EMPREINTES.json'))
 expected={'F27-PROLOC/'+n for n in manifest}|{'F27-PROLOC/EMPREINTES.json'}
 if set(names)!=expected:raise SystemExit('Liste des fichiers incorrecte.')
 for n,h in manifest.items():
  if hashlib.sha256(z.read('F27-PROLOC/'+n)).hexdigest()!=h:raise SystemExit('Fichier altéré : '+n)
 stage.mkdir(mode=0o700,exist_ok=True)
 z.extractall(stage)
print('4/4 Installation de F27 PROLOC. Gardez cette fenêtre ouverte...',flush=True)
subprocess.run(['python3',str(stage/'F27-PROLOC/deploy/install_server.py'),'--apply'],check=True)
print('Installation exécutée. Ne partagez aucun mot de passe. Transmettez uniquement le résultat de fin.',flush=True)
