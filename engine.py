"""Download state, atomic persistence and verified completion."""
import os
import stat
import json
import re
import shutil
import threading
import time
import hashlib
import uuid
import logging
from pathlib import Path
from copy import deepcopy
import libtorrent as lt
from catalog import Catalogue, public, restored, snapshot, key_for
from releases import BundleError, magnet_params, verified_file
from media_tracks import MediaError, prepare
from streaming import Preview

DOWNLOAD_STALL = 45
STREAM_STALL = 100
RETRY_DELAYS = (5, 15, 30, 60, 120)
CHECKING_STATES = {lt.torrent_status.states.names[name] for name in (
    'queued_for_checking','checking_files','allocating','checking_resume_data')}

def default_folder():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
            return Path(os.path.expandvars(winreg.QueryValueEx(key,'My Video')[0]))/'WWI'
    except Exception:return Path.home()/'Videos'/'WWI'

def disk(path):
    try:
        p=Path(path)
        while not p.exists() and p!=p.parent:p=p.parent
        u=shutil.disk_usage(p)
        return {'total':u.total,'free':u.free,'drive':p.drive}
    except OSError:return {}

def safe_name(title):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]',' ',title)[:95].strip(' .') or 'WWI'

class Engine:
    def __init__(self,home,folder=None):
        self.home=Path(home)
        self.cat=Catalogue(self.home/'cache')
        self.file=self.home/'state.json'
        self.lock=threading.RLock()
        self.conf=dict(lang='ru',theme='light',gradient_start='#6744df',gradient_end='#e6408a',scale=100,notify=True,background=False,animations=True,hide_card_controls=False,volume=100,muted=False,folder=str(folder or default_folder()),view='list')
        self.jobs={};self.library={};self.positions={};self.faves={};self.handles={}
        self.temporary={};self.watched={};self.ratings={};self.watchlist={};self.top_movies={}
        self.profile={'bio':'','nick':'','avatar':'','top':[],'rev':0}
        self.session=None;self.events=[];self.quitting=False;self.notify=None
        self.pending_priorities={}
        self.preview=None
        self.stop_event=threading.Event()
        self.media_slot=threading.Semaphore(1)
        if self.file.exists():
            try:
                state=json.loads(self.file.read_text('utf-8'))
                self.conf.update(state['conf'])
                self.conf.pop('icon_set',None)
                self.profile.update(state.get('profile',{}))
                for key in ('library','jobs','positions','faves','watched','ratings','watchlist','top_movies'):setattr(self,key,state.get(key,{}))
                for mid in self.profile['top']:
                    if mid in self.faves:self.top_movies.setdefault(mid,self.faves[mid])
                for collection in (self.faves,self.watchlist,self.top_movies):
                    for mid,m in collection.items():
                        collection[mid]=restored(m)
                        self.cat.pin_record(collection[mid])
                for j in (*self.library.values(),*self.jobs.values(),*self.watched.values(),*self.ratings.values()):
                    j['m']=restored(j['m'])
                    self.cat.pin_record(j['m'])
            except (ValueError,OSError,KeyError):
                logging.exception('Preferences')
                self.file.rename(self.file.with_name('state-'+uuid.uuid4().hex+'.bak'))
        self.stream_cache=self.home/'stream-cache'
        if self.stream_cache.is_dir():
            for child in self.stream_cache.iterdir():
                self._clean({'tmp':str(child)})
        for mid,j in self.jobs.items():
            j.update(rate=0,peers=0)
            if j['status']=='paused' and j.get('error')=='network':
                self._retry(mid)
            elif j['status']=='active' and j.get('stage')!='retry':
                self._resume(mid)
        self.thread=threading.Thread(target=self._run,daemon=True)
        self.thread.start()

    def save(self):
        with self.lock:
            data=dict(conf=self.conf,profile=self.profile,jobs=self.jobs,library=self.library,positions=self.positions,faves=self.faves,
                      watched=self.watched,ratings=self.ratings,watchlist=self.watchlist,top_movies=self.top_movies)
            tmp=self.file.with_suffix('.tmp')
            tmp.write_text(json.dumps(data,ensure_ascii=False),'utf-8')
            os.replace(tmp,self.file)

    def preferences(self,key,value):
        with self.lock:
            if key=='volume' and isinstance(value,int) and 0<=value<=100 or key=='muted' and isinstance(value,bool) or key=='lang' and value in ('ru','en') or key=='theme' and value in ('dark','light','chalk','gradient') or key in ('gradient_start','gradient_end') and isinstance(value,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',value) or key=='scale' and value in (80,90,100,110,120,125,130,140,150) or key in ('notify','background','animations','hide_card_controls') and isinstance(value,bool) or key=='view' and value in ('grid','list'):
                self.conf[key]=value
                self.save()
            return dict(self.conf)

    def _job(self,mid):
        return self.jobs.get(mid) or self.temporary.get(mid)

    @staticmethod
    def _film_id(m):
        return m.get('imdb') or m.get('base') or m['id']

    def _record_movie(self,mid):
        record=self._job(mid) or self.library.get(mid) or self.watched.get(mid)
        return record['m'] if record else self.cat.cache.get(mid)

    def get_position(self,mid,m):
        position=self.positions.get(self._film_id(m),self.positions.get(mid,[0,0]))
        if position[1]>0 and position[1]-position[0]<=1.5:
            return [0,position[1]]
        return position

    def position(self,mid,seconds,duration,finished=False):
        with self.lock:
            m=self._record_movie(mid)
            if m and 0<=seconds<=duration<=86400 and duration>0:
                position=[0 if finished else seconds,duration]
                if mid not in self.temporary:self.positions[mid]=position
                self.positions[self._film_id(m)]=position
                self.save()

    def viewed(self,mid):
        with self.lock:
            j=self.temporary.get(mid)
            if not j:return
            m=j['m']
            base=m.get('base') or m['id']
            if m['id']!=base:
                m=dict(m,id=base,base=None)
            self.watched[base]=dict(m=m,token=key_for(j['v']),mode=j['mode'],added=time.time())
            self.cat.pin_record(m)
            self.save()

    def rate(self,mid,score):
        with self.lock:
            m=self._record_movie(mid)
            if m and type(score) is int and 1<=score<=10:
                m=dict(m,id=m.get('base') or m['id'],base=None)
                self.ratings[self._film_id(m)]=dict(m=m,score=score,at=time.time())
                self.cat.pin(m)
                self.save()

    def _open(self,mid):
        if self.session is None:
            self.session=lt.session({'enable_dht':True,'announce_to_all_trackers':True,'enable_natpmp':False,'enable_upnp':False,'enable_lsd':False,
                'listen_interfaces':'0.0.0.0:0',
                'connections_limit':70,'close_redundant_connections':False,'min_reconnect_time':5,'urlseed_timeout':20,'urlseed_wait_retry':6,
                'validate_https_trackers':True,
                'alert_mask':lt.alert.category_t.error_notification | lt.alert.category_t.storage_notification | lt.alert.category_t.status_notification})
        j=self._job(mid)
        temp=Path(j['tmp'])
        if not re.fullmatch(r'\.ww[ci]-[0-9a-f]{32}',temp.name) or temp.is_symlink():raise ValueError()
        temp.mkdir(exist_ok=True,parents=True)
        variant=j['v']
        j.pop('stream_complete',None)
        if variant.get('magnet'):
            at=magnet_params(variant,temp)
            stage='metadata'
            j.pop('source',None)
        else:
            at,rel=self.cat.torrent(j['m'].get('base') or j['m']['id'],variant)
            at.save_path=str(temp)
            source=(temp/rel).resolve()
            if not source.is_relative_to(temp.resolve()) or source.suffix.lower()!='.mp4':
                raise ValueError('invalid media path')
            j['source']=str(source)
            stage='connecting'
        if mid in self.temporary and at.ti:
            at.file_priorities=[0]*at.ti.num_files()
        self.handles[mid]=self.session.add_torrent(at)
        j.update(status='active',error='',stage=stage,last=time.monotonic(),rate=0,peers=0)

    def start(self,mid,index,mode='original',stream_only=False):
        if mode not in ('ru','original','subs'):
            return 'read'
        m=self.cat.resolve(mid)
        mid=m['id']
        v=deepcopy(next(x for x in m['variants'] if key_for(x)==index) if isinstance(index,str) else m['variants'][int(index)])
        if mode=='ru' and not v.get('audio_ru') and m.get('audio_language')!='Russian':
            return 'audio'
        if mode=='subs' and not v.get('sub_ru'):
            return 'subs'
        if not v.get('magnet'):
            self.cat.retain(mid,v)
        m=snapshot(m)
        if v.get('duration'):m['duration']=v['duration']
        if v.get('archive'):
            m.update(edition=v['archive'],source='Internet Archive',page='https://archive.org/details/'+v['archive'])
            if not m.get('year'):m['year']=v.get('year','')
            if not m.get('date') and v.get('date','')[:4]==m.get('year'):m['date']=v.get('date','')
        with self.lock:
            if stream_only:
                return self._start_online(mid,m,v,mode)
            if self.preview and (self.preview.job['v']['hash']==v['hash'] or self._film_id(self.preview.job['m'])==self._film_id(m)):
                return 'stream_busy'
            if any(j['v']['hash']==v['hash'] for j in self.jobs.values()):
                return 'queued'
            if any(j.get('mode','original')==mode and (j.get('token')==v['token'] or
                (not v.get('magnet') and j['m'].get('base',j['m']['id'])==mid and j['size']==v['size']))
                and Path(j['path']).is_file() for j in self.library.values()):
                return 'installed'
            if mid in self.jobs or (mid in self.library and Path(self.library[mid]['path']).is_file()):
                m['base']=mid
                mid='copy-'+v['token']+'-'+mode
                m['id']=mid
            self.cat.pin(m)
            folder=Path(self.conf['folder'])
            multiplier=2 if v.get('magnet') else 1
            if disk(folder).get('free',0)<multiplier*v['size']+8000000:
                return 'space'
            tmp=folder/('.wwi-'+uuid.uuid4().hex)
            self.jobs[mid]=dict(m=m,v=v,mode=mode,done=0,rate=0,peers=0,status='active',tmp=str(tmp),error='')
            try:
                self._open(mid)
                self.save()
                return 'ok'
            except Exception as exc:
                logging.exception('Cannot add torrent')
                self._detach(mid)
                self.jobs.pop(mid,None)
                if tmp.is_dir():
                    try:tmp.rmdir()
                    except OSError:pass
                return 'bundle' if isinstance(exc,BundleError) else 'read'

    def _start_online(self,mid,m,v,mode):
        for key,j in self.library.items():
            if j.get('token')==v['token'] and j.get('mode','original')==mode and Path(j['path']).is_file():
                return {'status':'installed','id':key}
        if any(j['v']['hash']==v['hash'] or self._film_id(j['m'])==self._film_id(m) for j in self.jobs.values()):
            return {'status':'queued'}
        if self.preview:self.stop_preview(self.preview.token)
        playback_id='stream-'+uuid.uuid4().hex
        tmp=self.stream_cache/('.wwi-'+uuid.uuid4().hex)
        if disk(self.stream_cache).get('free',0)<64*1024**2:
            return {'status':'space'}
        j=dict(m=m,v=v,mode=mode,done=0,rate=0,peers=0,status='active',tmp=str(tmp),error='')
        self.temporary[playback_id]=j
        try:
            self._open(playback_id)
            return self.start_preview(playback_id)
        except Exception as exc:
            self._detach(playback_id,delete_files=True)
            self.temporary.pop(playback_id,None)
            self._clean(j)
            logging.exception('Cannot start online playback')
            return {'status':'bundle' if isinstance(exc,BundleError) else 'read'}

    def _detach(self,mid,delete_files=False):
        self.pending_priorities.pop(mid,None)
        h=self.handles.pop(mid,None)
        if h and h.is_valid():
            h.pause()
            self.session.remove_torrent(h,lt.options_t.delete_files if delete_files else 0)

    def _fail(self,mid,reason):
        with self.lock:
            self._detach(mid,delete_files=mid in self.temporary)
            job=self._job(mid)
            job.pop('retry_at',None)
            job.update(status='paused',error=reason,rate=0,peers=0,stage='paused')
            if mid in self.jobs:self.save()

    def _retry(self,mid):
        if mid in self.temporary:
            self._fail(mid,'network')
            return
        job=self.jobs[mid]
        step=min(job.get('retry_step',0),len(RETRY_DELAYS)-1)
        # Leave verified pieces in the staging folder for libtorrent to reuse.
        self._detach(mid)
        job.update(status='active',stage='retry',retry_at=time.time()+RETRY_DELAYS[step],
                   retry_step=step+1,error='',rate=0,peers=0)
        self.save()

    def _resume(self,mid):
        self.jobs[mid].pop('retry_at',None)
        try:self._open(mid)
        except BundleError:self._fail(mid,'bundle')
        except Exception:
            logging.exception('Cannot reopen download')
            self._fail(mid,'read')

    def action(self,mid,op):
        with self.lock:
            if op in ('favorite','watchlist','top'):
                m=self._record_movie(mid)
                if not m:return
                key=m.get('base') or m['id']
                collection={'favorite':self.faves,'watchlist':self.watchlist,'top':self.top_movies}[op]
                if key in collection:
                    collection.pop(key)
                    if op=='top':self.profile['top'].remove(key)
                elif op!='top' or len(self.profile['top'])<10:
                    collection[key]=snapshot(dict(m,id=key,base=None))
                    self.cat.pin(collection[key])
                    if op=='top':self.profile['top'].append(key)
            else:
                j=self.jobs.get(mid)
                if not j or j.get('stage')=='verifying':return
                h=self.handles.get(mid)
                if op=='pause' and j['status']=='active':
                    if h:h.pause()
                    j.pop('retry_at',None)
                    j.update(status='paused',rate=0,peers=0,stage='paused')
                elif op=='resume' and j['status']=='paused':
                    j.pop('retry_step',None)
                    if h:
                        h.resume()
                        j.update(status='active',stage='connecting' if j.get('source') else 'metadata',last=time.monotonic(),error='')
                    else:
                        self._resume(mid)
                elif op=='cancel':
                    self._detach(mid)
                    self.jobs.pop(mid)
                    threading.Thread(target=self._clean,args=(j,),daemon=True).start()
            self.save()

    def start_preview(self,mid):
        with self.lock:
            job=self.temporary.get(mid)
            if not job or job['status']!='active':
                return {'status':'network'}
            if self.preview:
                self.stop_preview(self.preview.token)
            self.preview=Preview(self,mid,job,job.get('mode','original'))
            return dict(status='ok',id=mid,token=self.preview.token,movie=public(job['m']),
                        mode=self.preview.mode,position=self.get_position(mid,job['m']),
                        online=mid in self.temporary)

    def stop_preview(self,token):
        with self.lock:
            active=self.preview
            if not active or active.token!=token:return
            active.stop()
            self.preview=None
            temporary=self.temporary.pop(active.mid,None)
            if temporary:
                self._detach(active.mid,delete_files=True)
                if self.quitting:self._clean(temporary)
                else:threading.Thread(target=self._clean,args=(temporary,40),daemon=True).start()

    def profile_bio(self,description,nick=None):
        with self.lock:
            self.profile['bio']=description.strip()[:160]
            if isinstance(nick,str):self.profile['nick']=' '.join(nick.split())[:32]
            self.save()

    def profile_avatar(self,path):
        with Path(path).open('rb') as file:
            data=file.read(6*1024**2+1)
        return self.save_avatar(data)

    def save_avatar(self,data):
        if len(data)>6*1024**2:
            return False
        fmt=''
        if data.startswith(b'\xff\xd8\xff'):fmt='jpg'
        if data.startswith(b'\x89PNG\r\n\x1a\n'):fmt='png'
        if data[:4]==b'RIFF' and data[8:12]==b'WEBP':fmt='webp'
        if not fmt:
            return False
        with self.lock:
            dest=self.home/('avatar.'+fmt)
            temp=dest.with_suffix('.tmp')
            temp.write_bytes(data)
            temp.replace(dest)
            self.profile.update(avatar=dest.name,rev=self.profile['rev']+1)
            self.save()
        return True

    @staticmethod
    def _clean(j,attempts=10):
        folder=Path(j['tmp'])
        if not re.fullmatch(r'\.ww[ci]-[0-9a-f]{32}',folder.name) or folder.is_symlink():return
        for _ in range(attempts):
            if not folder.exists():return
            try:
                # The only removable content is WWI's private torrent staging directory.
                shutil.rmtree(folder)
                return
            except OSError:time.sleep(.35)

    def _finish(self,mid):
        j=self.jobs[mid]
        source=Path(j['source'])
        v=j['v']
        mode=j.get('mode','original')
        expected=j.get('download_size',v['size'])
        captions=None
        video_info={}
        try:
            for _ in range(30):
                if source.exists() and source.stat().st_size==expected:break
                if self.stop_event.wait(.2):return
            if source.stat().st_size!=expected:raise ValueError('size')
            with source.open('rb') as f:
                if not v.get('magnet') and f.read(12)[4:8]!=b'ftyp': raise ValueError('mp4')
                if v.get('sha'):
                    f.seek(0)
                    sha=hashlib.sha1()
                    for block in iter(lambda:f.read(1024*1024),b''):
                        if self.quitting:return
                        sha.update(block)
                    if sha.hexdigest()!=v['sha']:raise ValueError('checksum')
            if v.get('magnet') or mode!='original':
                with self.media_slot:
                    if self.stop_event.is_set():
                        return
                    source,captions,video_info=prepare(source,Path(j['tmp']),j['m'],v,mode,self.stop_event)
            with self.lock:
                if self.quitting:return
                m=j['m']
                base=safe_name(m[self.conf['lang']])+' ('+m['year']+') '+v['label']
                if mode=='ru':base+=' [RU]'
                if mode=='subs':base+=' [RU subs]'
                dst=Path(j['tmp']).parent/(base+'.mp4')
                tries=0
                while dst.exists():
                    tries+=1;dst=dst.with_name(base+' ('+str(tries)+').mp4')
                caption_file=None
                if captions:
                    subs_dir=self.home/'captions'
                    subs_dir.mkdir(exist_ok=True)
                    caption_file=subs_dir/(hashlib.sha256(mid.encode()).hexdigest()+'.vtt')
                    tmp_caption=caption_file.with_suffix('.tmp')
                    shutil.copyfile(captions,tmp_caption)
                    tmp_caption.replace(caption_file)
                for i in range(25):
                    try:
                        source.rename(dst)
                        break
                    except PermissionError:
                        if i==24:raise
                        time.sleep(.1)
                self._install(mid,m,dst,v['label'])
                if caption_file:
                    self.library[mid]['captions']=str(caption_file)
                self.library[mid].update(token=key_for(v),mode=mode,w=video_info.get('width',v.get('w',0)),
                                         h=video_info.get('height',v.get('h',0)),provider=v.get('provider',''))
                self.jobs.pop(mid)
                self.save()
                self.events.append(mid)
                notifier=self.notify if self.conf['notify'] else None
            self._clean(j)
            if notifier:
                try:notifier(m[self.conf['lang']])
                except Exception:logging.exception('Notification')
        except InterruptedError:
            return
        except MediaError as x:
            if mid in self.jobs:
                self._fail(mid,str(x))
        except Exception as x:
            logging.exception('Finish')
            if mid in self.jobs:self._fail(mid,'integrity' if isinstance(x,ValueError) else 'read')

    def _install(self,mid,m,path,label):
        self.library[mid]=dict(m=m,path=str(path),size=path.stat().st_size,label=label,added=time.time())
        self.cat.pin(m)

    def add_local(self,paths):
        count=0
        with self.lock:
            for p in paths:
                path=Path(p)
                if not path.is_file() or path.suffix.lower() not in ('.mp4','.webm','.m4v','.mov','.mkv'):continue
                if any(Path(j['path'])==path for j in self.library.values()):continue
                mid='local-'+hashlib.sha256(str(path).encode()).hexdigest()[:24]
                m=dict(id=mid,ru=path.stem,en=path.stem,dr='',de='',sr='',se='',genres=[],art='',source='local',age='',duration=0,year='')
                self._install(mid,m,path,path.suffix[1:].upper())
                count+=1
            self.save()
        return count

    def _run(self):
        while not self.stop_event.wait(.06 if self.preview else .38):
            with self.lock:
                for mid,j in self.jobs.items():
                    if j['status']=='active' and j.get('stage')=='retry' and j.get('retry_at',0)<=time.time():
                        self._resume(mid)
                        self.save()
                if not self.session:
                    continue
                flushed=[]
                for alert in self.session.pop_alerts():
                    if isinstance(alert,lt.cache_flushed_alert):
                        flushed.append(alert.handle)
                    elif isinstance(alert,lt.read_piece_alert) and self.preview:
                        self.preview.accept_piece(alert)
                for mid,h in list(self.handles.items()):
                    j=self._job(mid)
                    if j['status']!='active':continue
                    streaming=mid in self.temporary
                    try:
                        if not h.is_valid():
                            self._retry(mid)
                            continue
                        s=h.status()
                        if s.errc.value():
                            logging.error('Torrent %s error %s',mid,s.errc.value())
                            self._fail(mid,'read')
                            continue
                        if j['stage']=='verifying':
                            if h in flushed:
                                j['stream_complete']=True
                                self._detach(mid)
                                threading.Thread(target=self._finish,args=(mid,),daemon=True).start()
                            elif time.monotonic()-j['last']>60:
                                self._fail(mid,'read')
                            continue
                        if s.state in CHECKING_STATES:
                            j.update(stage='checking',rate=0,last=time.monotonic())
                            continue
                        if mid in self.pending_priorities:
                            if h.get_file_priorities()==self.pending_priorities[mid]:
                                self.pending_priorities.pop(mid)
                                h.unset_flags(lt.torrent_flags.upload_mode)
                                j.update(last=time.monotonic(),stage='connecting')
                            elif time.monotonic()-j['last']>60:
                                self._fail(mid,'read')
                            continue
                        if not j.get('source'):
                            if s.has_metadata:
                                try:
                                    path,size,priorities=verified_file(h.torrent_file(),j['v'],Path(j['tmp']))
                                except BundleError:
                                    self._fail(mid,'bundle')
                                    continue
                                except ValueError:
                                    self._fail(mid,'release')
                                    continue
                                already_downloaded=min(j.get('done',0),size) if j.get('download_size')==size and path.is_file() else 0
                                if not streaming and disk(j['tmp']).get('free',0)<2*size-already_downloaded+8000000:
                                    self._fail(mid,'space')
                                    continue
                                if streaming:priorities=[0]*len(priorities)
                                self.pending_priorities[mid]=priorities
                                h.prioritize_files(priorities)
                                j.update(source=str(path),download_size=size,last=time.monotonic())
                            elif time.monotonic()-j['last']>(STREAM_STALL if streaming else DOWNLOAD_STALL):
                                self._retry(mid)
                            continue
                        if streaming:continue
                        expected=j.get('download_size',j['v']['size'])
                        done=min(s.total_wanted_done,expected)
                        if done>j['done']:
                            j['last']=time.monotonic()
                            j.pop('retry_step',None)
                        j.update(done=done,rate=s.download_payload_rate,peers=s.num_peers,
                                  stage='loading' if s.download_payload_rate else 'connecting')
                        if s.is_finished and s.total_wanted>0 and s.total_wanted_done>=s.total_wanted:
                            # Libtorrent can report all pieces present before queued disk writes finish.
                            j.update(stage='verifying',rate=0,done=expected,last=time.monotonic())
                            h.flush_cache()
                        elif time.monotonic()-j['last']>DOWNLOAD_STALL:
                            self._retry(mid)
                    except Exception:
                        logging.exception('Torrent tick')
                        self._fail(mid,'read')

    def remove_movie(self,mid,from_library):
        with self.lock:
            record=self.library.get(mid)
            watched=self.watched.get(mid)
            if not record and not watched:
                return False
            if record:
                path=Path(record['path'])
                try:
                    if not path.is_absolute():return False
                    if not stat.S_ISREG(path.lstat().st_mode):return False
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    logging.exception('Remove library video')
                    return False
            elif not from_library:
                return False
            if from_library:
                film_id=self._film_id((record or watched)['m'])
                self.library.pop(mid,None)
                for key in list(self.watched):
                    if self._film_id(self.watched[key]['m'])==film_id:
                        self.watched.pop(key)
                self.positions.pop(mid,None)
                self.save()
            return True

    def has_active(self):
        with self.lock:
            return any(job['status']=='active' for job in self.jobs.values())

    def snapshot(self,full=False):
        with self.lock:
            jobs=[dict(id=k,m=public(x['m']),label=x['v']['label'],size=x.get('download_size',x['v']['size']),mode=x.get('mode','original'),retryAt=x.get('retry_at'),**{a:x.get(a) for a in ('status','stage','rate','done','peers','error')}) for k,x in self.jobs.items()]
            res=dict(jobs=jobs,events=self.events)
            self.events=[]
            if full or res['events']:
                installed={self._film_id(j['m']) for j in self.library.values() if Path(j['path']).is_file()}
                history=[dict(id=k,m=public(x['m']),label='',size=0,mode=x['mode'],
                              exists=False,online=True,token=x['token'],w=0,h=0,path='',
                              position=self.get_position(k,x['m']),added=x['added'])
                         for k,x in self.watched.items() if self._film_id(x['m']) not in installed and k not in self.library]
                res.update(ratings=[dict(m=public(x['m']),score=x['score']) for x in sorted(self.ratings.values(),key=lambda x:-x['at'])],conf=dict(self.conf),profile=dict(self.profile),disk=disk(self.conf['folder']),favorites=[public(x) for x in self.faves.values()],
                    watchlist=[public(x) for x in self.watchlist.values()],topMovies=[public(x) for x in self.top_movies.values()],
                    library=[dict(id=k,m=public(j['m']),label=j['label'],size=j['size'],mode=j.get('mode','original'),captions=bool(j.get('captions')),token=j.get('token',''),w=j.get('w',0),h=j.get('h',0),exists=Path(j['path']).is_file(),
                                  position=self.get_position(k,j['m']),path=j['path'],added=j['added']) for k,j in sorted(self.library.items(),key=lambda x:-x[1]['added'])]+history)
                res['library'].sort(key=lambda row:-row['added'])
            if full:res['movies']=self.cat.home_movies()
            return res

    def shutdown(self):
        with self.lock:
            self.quitting=True
            self.stop_event.set()
            if self.preview:self.stop_preview(self.preview.token)
            if self.session:self.session.pause()
            self.save()
            for mid in list(self.handles):self._detach(mid)

