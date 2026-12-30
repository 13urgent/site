"""Verified, owner-approved existing audio only; no synthesis or old audio fallback."""
from __future__ import annotations
import array,hashlib,json,math,re,subprocess,sys,wave
from datetime import date
from pathlib import Path,PurePosixPath

ROOT=Path(__file__).resolve().parent
PUBLIC_ROOT='https://raw.githubusercontent.com/13urgent/site/gh-pages/'
SAMPLE_RATE=48000
BLOCK=480
NARRATION_PATHS={
 'urgent':'videos/linkedin-20261031/13urgent-linkedin-avec-voix.mp4',
 'mon_exploit':'videos/monexploit-20261123/13urgent-monexploit-voix-corrigee-20s.mp4',
 'chronoss':'videos/particuliers-20261102/13urgent-particuliers-avec-voix.mp4',
}

class AudioError(RuntimeError):pass

def sha(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(65536),b''):digest.update(chunk)
    return digest.hexdigest()

def validate_sha(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9a-f]{64}',value) or value=='0'*64:
        raise AudioError('mazik_sha_required')
    return value

def valid_path(s):
    if not isinstance(s,str) or not re.fullmatch(r'videos/[A-Za-z0-9_./-]+\.mp4',s):
        raise AudioError('mazik_media_path_invalid')
    p=PurePosixPath(s)
    if p.is_absolute() or any(x in ('.','..') for x in s.split('/')) or str(p)!=s:
        raise AudioError('mazik_media_path_invalid')
    return s

def local_asset(media,spec):
    path=valid_path(spec.get('path'));expected=validate_sha(spec.get('sha256'))
    root=Path(media).resolve();p=root/path
    if not p.is_file() or not p.resolve().is_relative_to(root) or p.stat().st_size>64*1024*1024 or sha(p)!=expected:
        raise AudioError('mazik_owned_asset_integrity_failed')
    return p

def inspect(path):
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)]))
    audio=[s for s in info['streams'] if s.get('codec_type')=='audio']
    video=[s for s in info['streams'] if s.get('codec_type')=='video']
    if len(audio)!=1 or len(video)!=1:raise AudioError('mazik_master_stream_invalid')
    return float(info['format']['duration']),audio[0]

def load(config):
    if config.get('daily_v2',{}).get('mazik_audio_manifest')!='mazik_audio_manifest.json':
        raise AudioError('mazik_manifest_required')
    try:
        data=json.loads((ROOT/'mazik_audio_manifest.json').read_text())
    except (OSError,ValueError):
        raise AudioError('mazik_manifest_missing_or_unreadable') from None
    if not isinstance(data,dict):raise AudioError('mazik_manifest_invalid')
    if data.get('schema_version')!=1 or not data.get('rotation') or not isinstance(data.get('tracks'),dict) or not isinstance(data.get('narration'),dict) or not isinstance(data.get('preseed'),dict):
        raise AudioError('mazik_manifest_invalid')
    try:date.fromisoformat(data['cutover'])
    except (TypeError,KeyError,ValueError):raise AudioError('mazik_cutover_invalid') from None
    return data

def cutover(manifest):return date.fromisoformat(manifest['cutover'])

def spec_for(manifest,day,slot,topic):
    if isinstance(day,str):day=date.fromisoformat(day)
    if day<cutover(manifest) or slot not in (0,1):raise AudioError('mazik_new_render_before_cutover')
    service=topic.get('service')
    if service not in NARRATION_PATHS:raise AudioError('mazik_narration_service_invalid')
    rotation=manifest['rotation'];start=cutover(manifest)
    if 'rotation_effective_from' in manifest or 'rotation_next' in manifest:
        try:effective=date.fromisoformat(manifest['rotation_effective_from'])
        except (KeyError,TypeError,ValueError):raise AudioError('mazik_rotation_effective_date_invalid') from None
        if effective<=start or not isinstance(manifest.get('rotation_next'),list) or not manifest['rotation_next']:
            raise AudioError('mazik_rotation_effective_date_invalid')
        if day>=effective:rotation=manifest['rotation_next'];start=effective
    if not isinstance(rotation,list) or not rotation:raise AudioError('mazik_rotation_empty')
    key=rotation[((day-start).days*2+slot)%len(rotation)]
    track=manifest['tracks'].get(key)
    voice=manifest['narration'].get(service)
    if not isinstance(track,dict) or track.get('artist')!='MAZIK' or not track.get('title') or not track.get('owner_authorization'):
        raise AudioError('mazik_track_not_authorized')
    if 'service_mixes' not in track and not valid_path(track.get('path')).startswith('videos/mazik/'):
        raise AudioError('mazik_track_not_authorized')
    validate_sha(track.get('sha256'))
    if type(track.get('source_duration_seconds')) not in (int,float) or type(track.get('excerpt_start_seconds')) not in (int,float) or not 0<=track['excerpt_start_seconds']<track['source_duration_seconds']<=3600:
        raise AudioError('mazik_excerpt_invalid')
    if not isinstance(voice,dict) or voice.get('path')!=NARRATION_PATHS[service] or voice.get('language')!='fr' or voice.get('clean_voice_verified') is not True or not voice.get('evidence'):
        raise AudioError('mazik_clean_french_narration_required')
    validate_sha(voice.get('sha256'))
    if voice['sha256']==track['sha256']:raise AudioError('mazik_voice_track_conflict')
    premix=None
    if 'service_mixes' in track:
        # The public asset is a complete French service advert, never an unaccompanied
        # master. Processed from the owner's actual locally downloaded album.
        mixes=track['service_mixes']
        if not isinstance(mixes,dict) or set(mixes)!=set(NARRATION_PATHS) or 'path' in track:
            raise AudioError('mazik_mix_service_mapping_invalid')
        premix=mixes[service]
        if not isinstance(premix,dict) or not valid_path(premix.get('path')).startswith('videos/mazik-ad-mixes/'):
            raise AudioError('mazik_mix_path_invalid')
        validate_sha(premix.get('sha256'))
        if premix.get('voice_source_sha256')!=voice['sha256'] or premix['sha256'] in (voice['sha256'],track['sha256']):
            raise AudioError('mazik_mix_voice_identity_invalid')
        metrics=premix.get('metrics',{})
        if not isinstance(metrics,dict) or metrics.get('source_audio_only_verified') is not True:
            raise AudioError('mazik_mix_proof_missing')
        try:
            if (not 5<=premix['duration_seconds']<=30.05 or premix['source_voice_correlation']<.90 or
                metrics['active_voice_mix_correlation']<.90 or metrics['digital_silence_windows_100ms']<3 or
                metrics['speech_active_rms_db']-metrics['music_under_speech_rms_db']<8 or
                metrics['peak_db']>-.9):raise AudioError('mazik_mix_proof_invalid')
        except (KeyError,TypeError):raise AudioError('mazik_mix_proof_invalid') from None
    preseed=manifest['preseed'].get(f'{day.isoformat()}/s{slot}')
    if preseed:
        if preseed.get('topic_id')!=topic.get('id') or preseed.get('track_id')!=key or not preseed.get('owner_approval'):
            raise AudioError('mazik_preseed_not_approved')
        validate_sha(preseed.get('sha256'));validate_sha(preseed.get('manifest_sha256'))
    return {'track_id':key,'track':track,'voice':voice,'preseed':preseed,'premix':premix,'service':service,'topic_id':topic.get('id'),'date':day.isoformat(),'slot':slot}

def verified_inputs(media,plan):
    vp=local_asset(media,plan['voice'])
    premix=plan.get('premix')
    mp=local_asset(media,premix or plan['track'])
    vd,va=inspect(vp);md,ma=inspect(mp)
    if not 5<=vd<=30.05 or va.get('channels')!=1:
        raise AudioError('mazik_clean_voice_format_invalid')
    if premix:
        if abs(md-vd)>.15 or abs(md-premix['duration_seconds'])>.15 or ma.get('channels')!=2:
            raise AudioError('mazik_mix_duration_or_channels_invalid')
        if plan['track']['source_duration_seconds']-plan['track']['excerpt_start_seconds']<vd:
            raise AudioError('mazik_excerpt_too_short')
    elif abs(md-plan['track']['source_duration_seconds'])>0.15 or md-plan['track']['excerpt_start_seconds']<vd:
        raise AudioError('mazik_excerpt_too_short')
    return vp,mp,vd

def prepare_mix(plan,vp,mp,duration,target):
    # For verified complete advertisement references, take the already-ducked
    # soundtrack without remixing/generating/retrieving any unaccompanied song.
    if plan.get('premix'):
        subprocess.run(['ffmpeg','-v','error','-y','-i',str(mp),'-map','0:a:0','-vn',
                        '-t',str(duration),'-ar',str(SAMPLE_RATE),'-ac','2','-c:a','pcm_s16le',str(target)],check=True)
        return plan['premix']['metrics'].copy()
    return mix_existing(vp,mp,duration,plan['track']['excerpt_start_seconds'],target)

def rms(values):
    return math.sqrt(sum(x*x for x in values)/max(1,len(values)))

def db(value):return 20*math.log10(max(value,1e-12))

def decode(path,seconds,start=0,pad=False):
    data=subprocess.check_output(['ffmpeg','-v','error','-ss',str(start),'-i',str(path),'-t',str(seconds),'-vn','-ar',str(SAMPLE_RATE),'-ac','2','-f','f32le','-'])
    samples=array.array('f');samples.frombytes(data)
    if sys.byteorder!='little':samples.byteswap()
    need=round(seconds*SAMPLE_RATE)*2
    if len(samples)<need:
        if not pad or need-len(samples)>int(SAMPLE_RATE*2*.02):raise AudioError('mazik_source_pcm_too_short')
        samples.extend([0.]*(need-len(samples)))  # retain source silence only
    del samples[need:]
    if not samples or not all(math.isfinite(x) for x in samples):raise AudioError('mazik_source_pcm_invalid')
    return samples

def mix_existing(vp,mp,duration,start,target):
    """Same 10ms speech activity / 100ms look-ahead + 250ms recovery as approved preview."""
    voice=decode(vp,duration,pad=True);music=decode(mp,duration,start)
    n=len(voice)//2
    active=[rms(voice[i:i+2*BLOCK])>10**(-38/20) for i in range(0,len(voice),2*BLOCK)]
    silence=sum(rms(voice[i:i+9600])<=1e-5 for i in range(0,len(voice)-9599,9600))
    if silence<3 or not any(active) or all(active):
        raise AudioError('mazik_clean_voice_silence_not_verified')
    gains=[1.0]*len(active)
    for i,yes in enumerate(active):
        if not yes:continue
        for j in range(max(0,i-10),min(len(gains),i+26)):
            k=j-i
            g=1-.72*(1+k/10) if k<0 else .28 if k<=2 else .28+.72*(k-2)/23
            gains[j]=min(gains[j],g)
    music_rms=rms(music)
    if music_rms<1e-5:raise AudioError('mazik_track_silent')
    base=10**(-17.5/20)/music_rms
    y=array.array('f');active_v=active_m=gaps_m=active_y=0.;vcross=0.;na=ng=0
    n_in=round(.12*SAMPLE_RATE);n_out=round(.45*SAMPLE_RATE)
    for i in range(n):
        pos=i/BLOCK-.5;j=math.floor(pos)
        if j<0:gain=gains[0]
        elif j>=len(gains)-1:gain=gains[-1]
        else:gain=gains[j]+(gains[j+1]-gains[j])*(pos-j)
        fade=min(1.,i/max(1,n_in-1),(n-1-i)/max(1,n_out-1))
        m_gain=base*gain*max(0.,fade)
        speech=active[min(i//BLOCK,len(active)-1)]
        for channel in (0,1):
            k=i*2+channel;v=voice[k];m=music[k]*m_gain;z=v+m;y.append(z)
            if speech:
                active_v+=v*v;active_m+=m*m;active_y+=z*z;vcross+=v*z;na+=1
            else:
                gaps_m+=m*m;ng+=1
    if not na or not ng:raise AudioError('mazik_voice_activity_unusable')
    vp_rms=math.sqrt(active_v/na);mp_rms=math.sqrt(active_m/na)
    if db(vp_rms)<-32 or db(vp_rms)-db(mp_rms)<8:
        raise AudioError('mazik_voice_not_intelligible_over_music')
    corr=vcross/math.sqrt(active_v*active_y) if active_v and active_y else 0
    if corr<0.90:raise AudioError('mazik_voice_mix_correlation_low')
    peak=max(abs(x) for x in y);scale=min(1.,10**(-1/20)/max(peak,1e-12))
    out=array.array('h',(round(max(-1.,min(1.,sample*scale))*32767) for sample in y))
    if sys.byteorder!='little':out.byteswap()
    with wave.open(str(target),'wb') as f:
        f.setparams((2,2,SAMPLE_RATE,n,'NONE','not compressed'));f.writeframes(out.tobytes())
    return {'speech_active_rms_db':round(db(vp_rms*scale),2),'music_under_speech_rms_db':round(db(mp_rms*scale),2),'music_in_gaps_rms_db':round(db(math.sqrt(gaps_m/ng)*scale),2),'peak_db':round(db(peak*scale),2),'active_voice_mix_correlation':round(corr,6),'digital_silence_windows_100ms':silence,'source_audio_only_verified':True}

def verify_existing(target,manifest_path,plan):
    target=Path(target);manifest_path=Path(manifest_path)
    if not target.is_file() or not manifest_path.is_file():
        raise AudioError('mazik_existing_media_proof_missing')
    m=json.loads(manifest_path.read_text());voice=m.get('voice',{});music=m.get('music',{})
    digest=sha(target)
    if (m.get('sha256')!=digest or m.get('topic_id')!=plan['topic_id'] or m.get('service')!=plan['service'] or
        m.get('editorial_date')!=plan['date'] or m.get('slot')!=plan['slot'] or voice.get('present') is not True or
        voice.get('source_sha256')!=plan['voice']['sha256'] or voice.get('content_and_tempo_preserved') is not True or
        voice.get('new_voice_generation') is not False or music.get('artist')!='MAZIK' or
        music.get('track')!=plan['track']['title'] or music.get('excerpt_start_seconds')!=plan['track']['excerpt_start_seconds'] or
        music.get('ducked_under_speech') is not True or music.get('paid_music') is not False):
        raise AudioError('mazik_existing_media_proof_invalid')
    pre=plan['preseed']
    if pre:
        # Exact owner-approved preview is immutable (its source file is the same song, not the public transcode).
        if digest!=pre['sha256'] or sha(manifest_path)!=pre['manifest_sha256'] or not m.get('owner_approval') or voice.get('source_silence_gaps_verified') is not True:
            raise AudioError('mazik_preseed_hash_mismatch')
    else:
        metrics=m.get('mazik_mix',{});verified=m.get('audio_metrics',{})
        if plan.get('premix') and (music.get('premixed_ad_source_sha256')!=plan['premix']['sha256'] or
                music.get('source_url')!=PUBLIC_ROOT+plan['premix']['path'] or metrics!=plan['premix']['metrics']):
            raise AudioError('mazik_premixed_ad_proof_invalid')
        if (music.get('kind')!='owner_approved_MAZIK_existing_track' or music.get('source_sha256')!=plan['track']['sha256'] or
            music.get('track_id')!=plan['track_id'] or music.get('only_music_source') is not True or
            voice.get('source_silence_gaps_verified') is not True or voice.get('correlation_to_approved_source_active_speech',0)<.85 or metrics.get('source_audio_only_verified') is not True or
            metrics.get('active_voice_mix_correlation',0)<.90 or
            metrics.get('speech_active_rms_db',-100)-metrics.get('music_under_speech_rms_db',100)<8 or 
            verified.get('correlation_to_expected_mix',0)<.85 or verified.get('mean_db',-100)<-35):
            raise AudioError('mazik_existing_media_mix_not_verified')
    return m
