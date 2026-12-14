"""Resolve available media from publisher APIs, with no bundled torrents or video URLs."""
from discovery import (Discovery, COLLECTIONS, TT, BID, B, CDN, get_json, get_detail, norm, strip_title, archive_find,
                       date_of, numeric_year, match_blender)
import concurrent.futures as cf
import time, logging, hashlib, random
from collections import OrderedDict
FILES=cf.ThreadPoolExecutor(7,thread_name_prefix='editions')
import html
import json
import re
import threading
from pathlib import Path
from urllib.parse import urlparse, urljoin
import libtorrent as lt
import requests
from releases import ReleaseIndex, is_bundle, lookup_id
from imdb_ratings import IMDbRatings
from featured import discover, HOME_LIMIT

ROOT = Path(__file__).resolve().parent
IDENT = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,112}')
MOVIE = re.compile(r'[^:|\\/<>"?*\x00-\x1f]{1,140}\.mp4', re.I)
LICENSE = re.compile(r'https?://(?:www\.)?creativecommons\.org/(?:publicdomain/(?:zero|mark)/1\.0|licenses/(?:publicdomain|by(?:-(?:nc|sa|nd|nc-sa|nc-nd))?/[1-4]\.0))/?(?:deed\.[\w-]+)?$', re.I)
C = 'https://archive.org/'
def fetch(url, limit, headers=None,*,host=None,timeout=10):
    for _ in range(6):
        p=urlparse(url)
        good=(p.hostname==host) if host else (p.hostname=='archive.org' or (p.hostname or '').endswith('.archive.org'))
        if p.scheme!='https' or not good or p.port not in (443,None) or p.username:
            raise ValueError('host')
        with requests.get(url,timeout=(4,timeout),stream=True,headers={'User-Agent':'WWI/1.5 (desktop movie library)',**(headers or {})},allow_redirects=False) as r:
            if r.is_redirect:
                url=urljoin(url,r.headers['Location'])
                continue
            r.raise_for_status()
            b=bytearray()
            for chunk in r.iter_content(65536):
                b.extend(chunk)
                if len(b)>limit: raise ValueError('size')
            return bytes(b)
    raise ValueError('redirect')

def clean(value, size=160):
    if isinstance(value,list): value=', '.join(map(str,value[:3]))
    text=re.sub('<[^>]*>',' ',html.unescape(str(value or '')))
    text=' '.join(text.split())
    if len(text)>size: return text[:size].rsplit(' ',1)[0].rstrip('.,')+'…'
    return text

def public(m):
    return {k:v for k,v in m.items() if k not in ('variants','page','editions','edition','thumbnail','uuid','resolved_at')}

def valid_license(d):
    return bool(LICENSE.fullmatch(clean(d.get('licenseurl'))))

def seed_ok(url):
    return re.fullmatch(r'https://[a-z0-9.-]+\.archive\.org/\d+/items/',url) is not None

def secure_torrent(raw, k, allowed):
    if not IDENT.fullmatch(k): raise ValueError('id')
    info=lt.bdecode(raw)[b'info']
    if info[b'name']!=k.encode() or len(info.get(b'files',[]))>1800 or not 16384<=info[b'piece length']<=16777216:
        raise ValueError('info')
    for f in info[b'files']:
        if b'symlink path' in f or b'l' in f.get(b'attr',b''): raise ValueError('link')
        for path in (f[b'path'],f.get(b'path.utf-8',[])):
            if len(path)>6:raise ValueError('path')
            for z in path:
                if not z or z in (b'.',b'..') or re.search(rb'[:\\/\x00-\x1f]',z): raise ValueError('path')
    # Drop tracker, node and web seed fields from remote torrents.
    data=lt.bencode({b'info':info})
    ti=lt.load_torrent_buffer(data).ti
    if ti.name()!=k or ti.num_files()!=len(info[b'files']): raise ValueError('torrent')
    inside={ti.files().file_path(i).replace('\\','/'):ti.files().file_size(i) for i in range(ti.num_files())}
    return data,str(ti.info_hashes().v1),[v for v in allowed if inside.get(k+'/'+v['name'])==v['size']]


def archived(d):
    k=d.get('identifier','')
    if not IDENT.fullmatch(k) or not valid_license(d):return None
    cols=d.get('collection') or []
    if not COLLECTIONS.intersection(cols if isinstance(cols,list) else [cols]):return None
    raw=clean(d.get('title'),150)
    if not raw or is_bundle(raw):return None
    name=strip_title(raw)
    y=numeric_year(d.get('year')) or numeric_year(raw)
    if norm(name)=='the general' and y=='1927':y='1926'
    desc=clean(d.get('description'),420)
    author=clean(d.get('creator'),75)
    return dict(id='ia-'+k,edition=k,ru=name,en=name,original=name,year=y,date='',age='',genres=['classic'],
        dr=author,de=author,sr=desc,se=desc,source='Internet Archive',duration=0,art='',page=C+'details/'+k)

def safe_image(b):
    if b.startswith(b'\xff\xd8'):return 'image/jpeg',b
    if b.startswith(b'\x89PNG'):return 'image/png',b
    if b[:4]==b'RIFF' and b[8:12]==b'WEBP':return 'image/webp',b
    raise ValueError('image')

def restored(m):
    """Update old cards without modifying a library path, a job's torrent or saved position."""
    mid=m['id']
    m={k:v for k,v in m.items() if k not in ('variants','resolved_at','editions','imdb_rating')}
    if m.get('art') and not (ROOT/'assets'/m['art']).is_file():m['art']=''
    if m.get('source')=='Internet Archive' and mid.startswith('ia-'):
        m['edition']=mid[3:]
    if mid=='ia-TheGeneral' or (norm(m.get('en'))=='the general' and m.get('year') in ('1926','1927')):
        m.update(ru='Паровоз «Генерал»',original='The General',year='1926',date='1926-12-31')
    m.setdefault('original',m.get('en',''))
    return m

def key_for(v):
    if v.get('magnet'):
        return hashlib.sha256((v['hash']+'|'+str(v['index'])+'|'+v.get('filename','')).encode()).hexdigest()[:20]
    return hashlib.sha256((v.get('hash','')+'|'+v['name']+'|'+str(v['size'])).encode()).hexdigest()[:20]

def snapshot(m):
    return {k:v for k,v in m.items() if k not in ('variants','editions','resolved_at')}

class Catalogue:
    def __init__(self,home):
        self.home=Path(home)
        self.home.mkdir(parents=True,exist_ok=True)
        self.cache=OrderedDict()
        self.release_index=ReleaseIndex()
        self.ratings=IMDbRatings(self.home/'imdb-ratings.tsv.gz')
        self.discovery=Discovery(archived)
        self.featured_movies=[]
        self.home_pending=OrderedDict()
        self.home_offset=50
        self.home_exhausted=False
        self.home_lock=threading.Lock()
        self.lock=threading.RLock()
        self.pinned=set()
        self.raw=OrderedDict()
        self.details=cf.ThreadPoolExecutor(4,thread_name_prefix='enrich')

    def home_movies(self):
        with self.lock:
            return [public(self.cache[mid]) for mid in self.featured_movies]

    def home_batch(self,loaded):
        with self.home_lock:
            if loaded==len(self.featured_movies):
                seen=set(self.featured_movies)
                while len(self.home_pending)<HOME_LIMIT and not self.home_exhausted:
                    movies,exhausted=discover(self.home_offset)
                    self.home_offset+=150
                    new={mid:m for mid,m in movies.items() if mid not in seen and mid not in self.home_pending}
                    self.home_pending.update(new)
                    self.home_exhausted=exhausted or not new
                with self.lock:
                    for _ in range(min(HOME_LIMIT,len(self.home_pending))):
                        mid,movie=self.home_pending.popitem(last=False)
                        self.cache.setdefault(mid,movie)
                        self.pinned.add(mid)
                        self.featured_movies.append(mid)
            return dict(movies=self.home_movies(),
                        more=bool(self.home_pending) or not self.home_exhausted)

    def pin(self,m):
        with self.lock:
            self.pinned.add(m['id'])
            self.cache.setdefault(m['id'],m)

    def search(self,query,page):
        items,more,errors=self.discovery.search(query,page)
        possible={m['id']:self.release_index.request(m['imdb']) for m in items if m['source']=='Cinemeta' and m.get('imdb')}
        limit=time.monotonic()+9
        filtered=[]
        for m in items:
            if m['source']!='Cinemeta':
                filtered.append(m)
                continue
            try:
                if possible[m['id']].result(timeout=max(.01,limit-time.monotonic())):
                    filtered.append(m)
            except Exception:
                if 'Torrentio' not in errors:errors.append('Torrentio')
        items=filtered
        with self.lock:
            for m in items:
                k=m['id']
                prev=self.cache.get(k)
                if prev:
                    if prev.get('ru')!=prev.get('en') and m['ru']==m['en']:m['ru']=prev['ru']
                    if prev.get('wiki') and not m.get('wiki'):m.update(sr=prev['sr'],wiki=prev['wiki'])
                    if prev.get('imdb') and not prev.get('info') and prev.get('de') and m.get('info'):
                        for field in ('duration','dr','de','genres','se','original','audio_language'):
                            if prev.get(field):m[field]=prev[field]
                        if not m.get('wiki'):m['sr']=prev.get('sr') or m['se']
                        m['info']=False
                    if prev.get('editions') and m.get('editions'):
                        m['editions']=list(dict.fromkeys(m['editions']+prev['editions']))
                    if prev.get('variants'):
                        m.update(variants=prev['variants'],resolved_at=prev.get('resolved_at',0))
                    if prev.get('date') and not m.get('date'):m['date']=prev['date']
                    if prev.get('imdb') and not m.get('imdb'):m['imdb']=prev['imdb']
                    if 'imdb_rating' in prev:m['imdb_rating']=prev['imdb_rating']
                self.cache[k]=m
                self.cache.move_to_end(k)
            # Never write query results to disk. Keep only a bounded working set for open views.
            for k in list(self.cache):
                if len(self.cache)<=300+len(self.pinned):break
                if k not in self.pinned:self.cache.pop(k,None)
        return dict(items=[public(m) for m in items],more=more,errors=errors)

    def enrich(self,mid,include_rating=True):
        m=self.cache.get(mid)
        if not m:return {}
        if m.get('info'):
            try:
                patch=self.details.submit(get_detail,dict(m)).result(timeout=11)
                with self.lock:
                    m.update(patch)
            except Exception:
                logging.info('Could not update movie details',exc_info=True)
        if include_rating and 'imdb_rating' not in m and m.get('source')!='local':
            try:
                imdb=m.get('imdb','')
                if not TT.fullmatch(imdb) and m.get('year') and m.get('en'):
                    imdb=lookup_id(m)
                if TT.fullmatch(imdb):
                    rating=self.ratings.lookup(imdb)
                    with self.lock:
                        m.update(imdb=imdb,imdb_rating=rating)
                else:
                    m['imdb_rating']=None
            except Exception:
                logging.info('Could not retrieve IMDb rating',exc_info=True)
        return public(m)

    def pin_record(self,m):
        self.pin(m)
        base=m.get('base')
        if base:
            self.pin(dict(m,id=base,base=None))

    def _raw(self,h,data):
        with self.lock:
            self.raw[h]=data
            self.raw.move_to_end(h)
            while len(self.raw)>48:self.raw.popitem(last=False)

    def _archive(self,k):
        if not IDENT.fullmatch(k):raise ValueError('identifier')
        j=json.loads(fetch(C+'metadata/'+k,8000000))
        meta=j['metadata']
        cols=meta.get('collection',[])
        if (meta.get('identifier')!=k or is_bundle(clean(meta.get('title'),300)) or not COLLECTIONS.intersection(cols if isinstance(cols,list) else [cols])
            or not valid_license(meta) or meta.get('mediatype')!='movies' or j.get('is_dark') or meta.get('access-restricted-item')):
            raise ValueError('not eligible')
        choices=[];torrent=None
        for f in j['files']:
            n=f.get('name','')
            if n==k+'_archive.torrent' and f.get('format')=='Archive BitTorrent':torrent=f
            if not MOVIE.fullmatch(n) or f.get('private') or not re.fullmatch('[a-f0-9]{40}',f.get('sha1','')):continue
            try:
                size=int(f['size']);h=int(f.get('height') or 0);w=int(f.get('width') or 0);d=round(float(f.get('length') or 0))
            except (TypeError,ValueError):continue
            if 500000<size<16000000000 and not re.search(r'(?:trailer|preview|sample)\b',n,re.I):
                choices.append(dict(name=n,sha=f['sha1'],size=size,label=str(h)+'p' if h else 'MP4',
                    duration=d,w=w,h=h,archive=k,date=date_of(meta.get('date')),year=numeric_year(meta.get('year'))))
        if not choices or not torrent:return []
        raw=fetch(C+'download/'+k+'/'+k+'_archive.torrent',5000000)
        if torrent.get('sha1') and hashlib.sha1(raw).hexdigest()!=torrent['sha1']:raise ValueError('descriptor changed')
        data,h,choices=secure_torrent(raw,k,choices)
        seeds=['https://'+j[a]+j['dir'].rsplit('/',1)[0]+'/' for a in ('d1','d2') if j.get(a) and j.get('dir')]
        for v in choices:v.update(hash=h,tor=h+'.torrent',seeds=[s for s in seeds if seed_ok(s)])
        self._raw(h,data)
        return choices

    def _blender_file(self,x):
        url=x['torrentUrl']
        if not re.fullmatch(B+r'/lazy-static/torrents/[a-f0-9-]+-\d+\.torrent',url):raise ValueError('torrent url')
        if not re.fullmatch(B+r'/object-storage/web_videos/[a-f0-9-]+-\d+\.mp4',x['fileUrl']):raise ValueError('media url')
        raw=fetch(url,3500000,host='video.blender.org')
        info=lt.bdecode(raw)[b'info']
        if b'files' in info or b'symlink path' in info or b'l' in info.get(b'attr',b''):raise ValueError('file')
        data=lt.bencode({b'info':info})
        ti=lt.load_torrent_buffer(data).ti
        if ti.num_files()!=1 or ti.total_size()!=x['size'] or not MOVIE.fullmatch(ti.name()):raise ValueError('file')
        h=str(ti.info_hashes().v1)
        self._raw(h,data)
        return dict(name=ti.name(),hash=h,tor=h+'.torrent',url=x['fileUrl'],size=x['size'],descriptor=url,
            w=int(x['width']),h=int(x['height']),label=x['resolution']['label'])

    def _blender(self,m):
        rows=self.discovery.blender()
        item=next((x for x in rows if x['uuid']==m.get('uuid') or (not m.get('uuid') and match_blender(m,x))),None)
        if not item:raise ValueError('publisher')
        uid=item['uuid']
        if not BID.fullmatch(uid):raise ValueError()
        data=get_json(B+'/api/v1/videos/'+uid)
        if data['uuid']!=uid or data['channel']['name']!='blender_open_movies':raise ValueError('channel')
        fs=[FILES.submit(self._blender_file,x) for x in data['files'] if x.get('hasVideo')]
        choices=[]
        for f in cf.as_completed(fs):
            try:choices.append(f.result())
            except Exception:logging.warning('Blender edition unavailable',exc_info=True)
        if not choices:raise ValueError('no verified files')
        m.update(page=B+'/w/'+uid,uuid=uid)
        return choices

    def _editions(self,m):
        ids=list(m.get('editions') or [])
        main=m.get('edition') or (m['id'][3:] if m['id'].startswith('ia-') else None)
        if main and main not in ids:ids.insert(0,main)
        if not m.get('editions') or (len(ids)==1 and m.get('year')):
            try:
                docs,_=archive_find([m['en']],1)
                for d in docs:
                    a=archived(d)
                    if not a or norm(a['en'])!=norm(m['en']):continue
                    if m.get('year') and a.get('year')!=m['year']:continue
                    if a['edition'] not in ids:ids.append(a['edition'])
            except Exception:
                if not ids:raise
        return ids

    def resolve(self,mid):
        m=self.cache[mid]
        if m.get('base') and m['base'] in self.cache:
            return self.resolve(m['base'])
        if m.get('variants') and time.monotonic()-m.get('resolved_at',0)<900:return m
        if m.get('info'):self.enrich(mid,include_rating=False)
        choices=[]
        unavailable=0
        community=None
        if m['source']!='Blender Studio' and m.get('imdb'):
            community=self.release_index.request(m['imdb'])
        if m['source']=='Blender Studio':
            choices=self._blender(m)
        elif m['source']=='Internet Archive':
            ids=self._editions(m)
            fs=[FILES.submit(self._archive,k) for k in ids[:12]]
            for f in cf.as_completed(fs):
                try:choices.extend(f.result())
                except Exception:unavailable+=1

        if not community and not choices and m['source']!='Blender Studio':
            try:
                imdb=lookup_id(m)
                if imdb:
                    m['imdb']=imdb
                    community=self.release_index.request(imdb)
            except Exception:
                unavailable+=1
        choices.sort(key=lambda i:(-i['h'],-i['w'],-i['size'],i['name']))
        if community:
            try:choices.extend(dict(v,imdb=m['imdb']) for v in community.result(timeout=12))
            except Exception:unavailable+=1
        if not choices:
            if unavailable:raise OSError('download index unavailable')
            raise LookupError('no edition')
        unique=[];seen=set()
        for v in choices:
            key=v.get('sha') or key_for(v)
            if not v.get('magnet'):
                v.update(provider=m['source'],audio_ru=False,audio_original=True,sub_ru=False,seeders=None)
            if key in seen:continue
            seen.add(key);v['token']=key_for(v)
            unique.append(v)
        def resolution(variant):
            label=re.match(r'(\d+)[pi]',variant.get('label',''))
            return int(label[1]) if label else variant.get('h',0)
        unique.sort(key=lambda variant:(resolution(variant),variant['size']),reverse=True)
        with self.lock:
            if unique[0].get('archive'):
                m['page']=C+'details/'+unique[0]['archive']
                m['source']='Internet Archive'
                m['edition']=unique[0]['archive']
            m.update(variants=unique,resolved_at=time.monotonic())
            if not m['duration']:m['duration']=unique[0].get('duration',0)
            if mid in self.cache:self.cache[mid].update(m)
        return m

    def thumbnail(self,mid):
        m=self.cache.get(mid,{})
        tid=m.get('imdb','')
        if TT.fullmatch(tid):
            try:return safe_image(fetch(CDN+tid+'/img',3000000,host='images.metahub.space',timeout=6))
            except Exception:pass
        k=m.get('edition') or (mid[3:] if mid.startswith('ia-') else '')
        if IDENT.fullmatch(k):
            return safe_image(fetch(C+'services/img/'+k,2500000))
        thumb=m.get('thumbnail','')
        if not thumb and m.get('source')=='Blender Studio':
            movie=next((x for x in self.discovery.blender() if x['uuid']==m.get('uuid') or match_blender(m,x)),None)
            if movie:
                thumb=movie.get('previewPath') or movie.get('thumbnailPath') or ''
                m['thumbnail']=thumb
        if thumb.startswith(('/lazy-static/','/static/')):return safe_image(fetch(B+thumb,2600000,host='video.blender.org'))
        raise ValueError('poster')

    def retain(self,mid,v):
        # Only selected jobs require a persistent descriptor. A prior build stored filenames instead of hashes.
        h=v['hash']
        if not re.fullmatch('[0-9a-f]{40}',h):raise ValueError()
        file=self.home/(h+'.torrent')
        if not file.exists():
            data=self.raw.get(h)
            if not data:
                legacy=v['tor']
                if v.get('archive') or mid.startswith('ia-'):
                    self._archive(v.get('archive') or mid[3:])
                elif v.get('descriptor') or re.fullmatch(r'[a-f0-9-]+-\d+\.torrent',legacy):
                    url=v.get('descriptor') or B+'/lazy-static/torrents/'+legacy
                    if not url.startswith(B+'/lazy-static/torrents/'):raise ValueError()
                    b=fetch(url,3500000,host='video.blender.org')
                    data=lt.bencode({b'info':lt.bdecode(b)[b'info']})
                if data is None:data=self.raw.get(h)
            if not data or str(lt.load_torrent_buffer(data).ti.info_hashes().v1)!=h:raise ValueError('changed')
            with self.lock:
                tmp=file.with_suffix('.tmp')
                tmp.write_bytes(data);tmp.replace(file)
        v['tor']=file.name

    def torrent(self,mid,v):
        self.retain(mid,v)
        name=v['tor']
        if Path(name).name!=name or not name.endswith('.torrent'):raise ValueError()
        folder=self.home
        at=lt.load_torrent_file(str(folder/name))
        ti=at.ti
        if str(ti.info_hashes().v1)!=v['hash']:raise ValueError('hash')
        if v.get('archive') or mid.startswith('ia-'):
            name=(v.get('archive') or mid[3:])+'/'+v['name']
            at.url_seeds=[s for s in v['seeds'] if seed_ok(s)]+[C+'download/']
            at.trackers=[]
        else:
            name=v['name']
            if ti.num_files()!=1 or not MOVIE.fullmatch(v['name']) or not v['url'].startswith('https://video.blender.org/'):raise ValueError('source')
            at.url_seeds=[v['url']]
            at.trackers=['https://video.blender.org/tracker/announce']
        at.http_seeds=[];at.dht_nodes=[]
        at.flags |= lt.torrent_flags.override_trackers | lt.torrent_flags.override_web_seeds | lt.torrent_flags.disable_pex | lt.torrent_flags.disable_dht
        at.flags &= ~(lt.torrent_flags.auto_managed | lt.torrent_flags.paused)
        fs=ti.files()
        idx=next(i for i in range(ti.num_files()) if fs.file_path(i).replace('\\','/')==name and fs.file_size(i)==v['size'])
        at.file_priorities=[4 if i==idx else 0 for i in range(ti.num_files())]
        return at, name

