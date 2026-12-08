import hashlib,io,json,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import server

def archive(extra=None):
 files={n:b'# simulated' for n in ('app.py','client_portal.py','fleet_care.py','documents.py','Dockerfile','requirements.txt','backup.py')};files.update(extra or {})
 m={'application':'proloc','version':'1.1.1','files':{n:hashlib.sha256(b).hexdigest()for n,b in files.items()}}
 out=io.BytesIO()
 with zipfile.ZipFile(out,'w')as z:
  for n,b in files.items():z.writestr(n,b)
  z.writestr('maintenance-manifest.json',json.dumps(m))
 raw=out.getvalue();return raw,hashlib.sha256(raw).hexdigest()
class ProlocTests(unittest.TestCase):
 def test_command_and_isolation(self):
  self.assertEqual(server.command_parts('status proloc'),['status','proloc'])
  for value in ('status proloc; id','deploy proloc ../xx','status /root','bash','status proloc extra'):
   with self.assertRaises(ValueError):server.command_parts(value)
  self.assertEqual(server.compose('proloc'),['docker','compose'])
 def test_no_configs_keys_or_other_services(self):
  raw,digest=archive();server.unpack(raw,'proloc',digest)
  for n in ('compose.yaml','.env','deploy/install_server.py','../app.py','static/config.key','server.py','data/proloc.sqlite3','static/../../bad.py'):
   with self.subTest(n=n),self.assertRaises(ValueError):
    raw,digest=archive({n:b'bad'});server.unpack(raw,'proloc',digest)
 def exercise(self,fail=False):
  raw,digest=archive();commands=[]
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);(root/'app.py').write_bytes(b'old')
   def run(args,app):
    self.assertEqual(app,'proloc');commands.append(args)
    if args[-3:]==['ps','-q','proloc']:return SimpleNamespace(stdout=b'a'*64)
    if 'inspect'in args:
     return SimpleNamespace(stdout=b'{"Status":"running","Health":{"Status":"healthy"}}' if '.State' in ' '.join(args) else b'sha256:old')
    if 'build'in args and fail:raise RuntimeError('simulated build failure')
    return SimpleNamespace(stdout=b'')
   with patch.dict(server.ROOTS,{'proloc':root}),patch.object(server,'run',side_effect=run):
    if fail:
     with self.assertRaises(RuntimeError):server.deploy('proloc',digest,raw)
     self.assertEqual((root/'app.py').read_bytes(),b'old')
     self.assertIn(['docker','image','tag','sha256:old','f27-proloc:1.1.0'],commands)
    else:
     self.assertEqual(server.deploy('proloc',digest,raw)['status'],'update_complete')
     self.assertEqual(server.deploy('proloc',digest,raw)['already_applied'],True)
   backup=['docker','compose','exec','-T','proloc','python','backup.py','--destination','/data/backups']
   self.assertIn(backup,commands)
   self.assertLess(commands.index(backup),next(i for i,c in enumerate(commands)if 'build'in c))
   self.assertFalse(any('down'in c or 'https'in c or 'ecmr'in c or 'tms'in c for c in commands))
 def test_success_and_dedup(self):self.exercise()
 def test_rollback(self):self.exercise(True)
if __name__=='__main__':unittest.main()
