"""Schedule the two owner-approved action capsules in existing daily slots."""
from datetime import date,datetime,timedelta,timezone
import argparse,json,os
from pathlib import Path
import daily_v2 as d
from cadence_v2_api import Client,P,hashed,desired
DATES=[date(2026,12,20),date(2026,12,21)]

def plans(topics,config):
 return [d.entry(day,0,service,topics,config)for day in DATES for service in ('linkedin','tiktok')]

def validate_capacity(rows,state,posts,config):
 known={v.get('buffer_post_fingerprint')for v in state.get('posts',{}).values()}
 for service,role in [('linkedin','founder'),('tiktok','tiktok')]:
  queued=[v for v in rows if v['role']==role and v.get('status')in ('scheduled','sending')]
  if any(hashed(v['id'])not in known for v in queued):raise P.SafeFailure('owner_unknown_queued_post')
  missing=sum(v['service']==service and v['id']not in state.get('posts',{})for v in posts)
  if len(queued)+missing>config['daily_v2']['buffer_free_limit_per_channel']:raise P.SafeFailure('owner_free_queue_capacity_reached')

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['probe','publish'],default='probe');args=parser.parse_args()
 config=d.settings();topics=d.catalogue();posts=plans(topics,config);client=Client(os.environ.get('BUFFER_API_KEY'));rows=client.scan()
 if any(d.topic_for(day,0,topics,config).get('visual_footage')!='owner-actions-20261216'for day in DATES):raise P.SafeFailure('owner_footage_topic_not_configured')
 if args.mode=='probe':d.pipeline.write_summary({'status':'owner_accounts_checked','posts_created':0,'slots':d.safe_slots(posts)});return
 media,sd=d.pipeline.setup_runtime();sp=sd/'state.json';state=json.loads(sp.read_text());validate_capacity(rows,state,posts,config)
 now=datetime.now(timezone.utc)
 if any(d.moment(p['due_at'])<=now+timedelta(minutes=2)for p in posts):raise P.SafeFailure('owner_slot_no_longer_future')
 d.prepare_media({(day,0)for day in DATES},media,topics,config)
 report=P.run(client,'publish',{'posts':posts},sp,d.pipeline.REPO/'.runtime/owner-action-publish.json',checkpoint=lambda:d.pipeline.checkpoint(sd))
 if not report['ok']:raise P.SafeFailure('owner_schedule_requires_review')
 latest=json.loads(sp.read_text());observed={hashed(r['id']):r for r in client.scan()};verified=[]
 for post in posts:
  record=latest['posts'][post['id']];row=observed.get(record.get('buffer_post_fingerprint'))
  if not row or not desired(row,post):raise P.SafeFailure('owner_schedule_readback_failed')
  verified.append({'id':post['id'],'service':post['service'],'due_at':post['due_at'],'status':'scheduled','video_url':post['video_url'],'voice_and_music':True,'ai_disclosed':post['service']=='tiktok'})
 result={'status':'owner_action_capsules_scheduled','new_posts_scheduled':sum(r.get('status')=='scheduled'for r in report['posts']),'already_recorded':sum(r.get('status')=='already_recorded'for r in report['posts']),'verified':verified,'posted_publicly':False}
 P.atomic_json(d.pipeline.REPO/'.runtime/owner-action-result.json',result);d.pipeline.write_summary(result)
if __name__=='__main__':
 try:main()
 except Exception as error:
  code=str(error)if error.__class__.__name__in ('SafeFailure','Failure')else'owner_action_schedule_failed'
  if not __import__('re').fullmatch('[a-z0-9_]+',code):code='owner_action_schedule_failed'
  d.pipeline.write_summary({'status':'blocked','error':code,'no_blind_retry':True});raise SystemExit(2)
