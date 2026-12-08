"""One-off owner-requested notification of Farouk activation and first login."""
import base64,hashlib,json,os,time,urllib.request
from datetime import datetime,timezone
from cryptography.hazmat.primitives.serialization import load_ssh_private_key
import run_campaign
import send_service_reply as delivery

def read_access(key):
 stamp=int(time.time());signature=load_ssh_private_key(key.strip().encode(),password=None).sign(('f27-proloc:owner-status:farouk:'+str(stamp)).encode())
 raw=json.dumps({'at':stamp,'signature':base64.b64encode(signature).decode()}).encode()
 request=urllib.request.Request('https://f27-proloc.13urgent.fr/api/staff/owner-status',data=raw,headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(request,timeout=25)as r:return json.load(r)

def disable():
 token=os.environ.get('GH_TOKEN','')
 if not token:return
 request=urllib.request.Request('https://api.github.com/repos/13urgent/site/actions/workflows/proloc-access-monitor.yml/disable',data=b'',method='PUT',headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','User-Agent':'13urgent-owner-monitor'})
 with urllib.request.urlopen(request,timeout=20)as r:pass

def payload(status):
 first=status.get('first_login');stage='login'if first else'activation'
 body=('Bonjour Haekel,\n\n'+('Farouk a activé son accès gérant F27 PROLOC et s’est connecté à l’application.\nPremière connexion enregistrée : '+first if first else'Farouk a activé son accès gérant F27 PROLOC et choisi son mot de passe. Sa première connexion n’est pas encore enregistrée par le suivi.')+'\n\nLa validation des conditions de location dans les paramètres est '+('déclarée effectuée.'if status.get('conditions_reviewed')else'encore à effectuer.')+' Cette alerte ne confirme pas à elle seule l’installation de l’application sur son téléphone ni le paramétrage complet des assurances.\n\nApplication : https://f27-proloc.13urgent.fr\n\nSuivi F27 PROLOC')
 return {'request_id':'proloc-owner-first-'+stage+'-20261208','to':'contact@13urgent.fr','subject':'F27 PROLOC — '+('Farouk s’est connecté'if first else'Farouk a activé son accès'),'body':body}

def main():
 if datetime.now(timezone.utc)>datetime(2026,12,16,tzinfo=timezone.utc):disable();print(json.dumps({'status':'monitor_expired'}));return
 status=read_access(os.environ['CHRONOSS_MAINTENANCE_SSH_KEY'])
 if not status.get('activated'):print(json.dumps({'status':'waiting_for_activation','emails_sent':0}));return
 data=payload(status);digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
 _,state_dir=run_campaign.pipeline.setup_runtime()
 result=delivery.deliver(data,digest,state_dir/'mail-state.json',os.environ['CONTACT_MAIL_PASSWORD'],lambda:run_campaign.checkpoint(state_dir))
 print(json.dumps({'status':result['status'],'first_login_recorded':bool(status.get('first_login')),'emails_sent':result.get('emails_sent',0)}))
 if status.get('first_login')and result['status']in ('accepted_and_archived','already_recorded','archive_reconciled_without_resend'):disable()

if __name__=='__main__':
 try:main()
 except Exception as error:print(json.dumps({'status':'monitor_failed','error_type':type(error).__name__}));raise SystemExit(1)
