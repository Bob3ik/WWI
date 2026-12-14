"""Live title search. Metadata providers never supply download URLs."""
import concurrent.futures as cf
import time
import re
import threading
import json
from urllib.parse import quote
import requests

C = 'https://archive.org/'
B = 'https://video.blender.org'
CM = 'https://v3-cinemeta.strem.io/'
CDN = 'https://images.metahub.space/poster/medium/'
WD = 'https://www.wikidata.org/w/api.php'
HEAD={'User-Agent':'WWI/1.5 (Windows desktop movie catalog)'}
COLLECTIONS={'feature_films','silent_films','Film_Noir','classic_cartoons','short_films'}
TT=re.compile(r'tt\d{5,12}')
BID=re.compile('[a-f0-9-]{36}')
POOL=cf.ThreadPoolExecutor(7,thread_name_prefix='search')
def get_json(url,params=None,timeout=6):
    with requests.get(url,params=params,headers=HEAD,timeout=(4,timeout),allow_redirects=False) as r:
        if r.status_code!=200 or len(r.content)>8000000:raise OSError(str(r.status_code))
        return json.loads(r.content)

def norm(txt):
    return ' '.join(re.findall(r'[^\W_]+',str(txt or '').lower().replace('ё','е')))

def date_of(txt):
    s=str(txt or '')[:10]
    return s if re.fullmatch(r'(?:18|19|20)\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])',s) else ''

def numeric_year(txt):
    m=re.search(r'(?<!\d)(?:18[89]|19\d|20\d)\d(?!\d)',str(txt or ''))
    return m[0] if m else ''

def sane(s,n=180):
    return ' '.join(str(s or '').split())[:n]

def localized(books):
    # Batch label lookup by title and year. A weak title-only match cannot relabel a remake.
    titles=[]
    for m in books:
        name=m['en']
        if not name or len(name)>70 or '|' in name:continue
        titles.extend([name,name+' (film)',name+' ('+m['year']+' film)'])
    if not titles:return {}
    ent=get_json(WD,dict(action='wbgetentities',format='json',sites='enwiki',titles='|'.join(dict.fromkeys(titles[:45])),
        props='labels|descriptions|sitelinks',languages='ru|en',sitefilter='ruwiki|enwiki'),4)['entities']
    labels={}
    for e in ent.values():
        ds=e.get('descriptions') or {}
        en=ds.get('en',{}).get('value','')
        ru=ds.get('ru',{}).get('value','')
        if not re.search(r'film|movie|фильм|кино',en+' '+ru,re.I):continue
        year=numeric_year(en) or numeric_year(ru)
        links=e.get('sitelinks',{}) or {}
        title=links.get('enwiki',{}).get('title','').split(' (')[0]
        names=e.get('labels',{}) or {}
        translated=names.get('ru',{}).get('value') or links.get('ruwiki',{}).get('title','').split(' (')[0]
        if year and translated:
            for s in [title,names.get('en',{}).get('value','')]:
                if s:labels[norm(s),year]=(translated,ru,links.get('ruwiki',{}).get('title',''),e['id'])
    return labels

def introductions(labels):
    topics={v[2]:v[3] for v in labels.values() if v[2]}
    if not topics:return {}
    params=dict(action='query',format='json',formatversion=2,titles='|'.join(list(topics)[:18]),
        prop='extracts|pageprops',exintro=1,explaintext=1,exchars=480,exlimit=18,ppprop='wikibase_item')
    pages=get_json('https://ru.wikipedia.org/w/api.php',params,4)['query']['pages']
    out={}
    for p in pages:
        qid=(p.get('pageprops') or {}).get('wikibase_item')
        if not qid or qid not in topics.values() or not p.get('extract'):continue
        txt=sane(p['extract'].replace('́',''),470)
        if len(txt)>420:txt=txt[:410].rsplit(' ',1)[0].rstrip('.,')+'…'
        out[qid]=dict(wiki=int(p['pageid']),sr=txt)
    return out

def cine_titles(q):
    r=get_json(CM+'catalog/movie/top/search='+quote(q,safe='')+'.json')
    out=[]
    for x in r.get('metas',[]):
        tid=x.get('id','')
        name=sane(x.get('name'))
        if not TT.fullmatch(tid) or x.get('type')!='movie' or not name:continue
        y=numeric_year(x.get('releaseInfo'))
        out.append(dict(id=tid,imdb=tid,ru=name,en=name,original=name,year=y,date='',age='',genres=[],
            sr='',se='',dr='',de='',art='',source='Cinemeta',duration=0,info=True))
    return out

GENRES={'animation':'animation','action':'action','crime':'crime','mystery':'crime','adventure':'adventure',
    'drama':'drama','comedy':'comedy','fantasy':'fantasy','sci-fi':'scifi','horror':'horror','romance':'romance',
    'thriller':'thriller','documentary':'doc','family':'family','war':'war','western':'western','history':'history'}
def get_detail(m):
    tid=m.get('imdb','')
    if not TT.fullmatch(tid):return {}
    d=get_json(CM+'meta/movie/'+tid+'.json')['meta']
    if d.get('id')!=tid or d.get('type')!='movie':return {}
    dur=re.search(r'\d+',str(d.get('runtime','')))
    genre=[GENRES[g.lower()] for g in d.get('genres',[]) if g.lower() in GENRES]
    direct=d.get('director',[])
    author=sane(', '.join(direct[:3]) if isinstance(direct,list) else direct)
    day=date_of(d.get('released'))
    desc=sane(d.get('description'),650)
    country=d.get('country') or ''
    if isinstance(country,list):
        country=', '.join(map(str,country))
    if not isinstance(country,str):
        country=''
    original=m.get('original','')
    if isinstance(country,str) and country.startswith(('Russia','Soviet Union')) and re.search('[а-яА-Я]',m['ru']):original=m['ru']
    if day and m.get('year') and day[:4]!=m['year']:day=''

    english_countries=('United States','United Kingdom','Canada','Australia','New Zealand','Ireland')
    audio_language = 'English' if country.startswith(english_countries) else 'Russian' if country.startswith(('Russia','Soviet Union')) else ''
    countries={'France':'French','Germany':'German','Italy':'Italian','Spain':'Spanish','Japan':'Japanese','South Korea':'Korean',
               'China':'Chinese','Hong Kong':'Chinese','Brazil':'Portuguese','Argentina':'Spanish','Mexico':'Spanish','Sweden':'Swedish',
               'Turkey':'Turkish','Poland':'Polish','Iran':'Persian','Denmark':'Danish','Netherlands':'Dutch'}
    if not audio_language:
        audio_language=next((v for k,v in countries.items() if country.startswith(k)), '')
    return dict(audio_language=audio_language,year=m['year'] or day[:4],date=m.get('date') or day,se=desc or m.get('se',''),
        sr=m.get('sr','') if m.get('wiki') else desc or m.get('sr',''),de=author or m.get('de',''),dr=author or m.get('dr',''),
        original=original,duration=int(dur[0])*60 if dur else m.get('duration',0),
        genres=list(dict.fromkeys(genre)) or m['genres'],info=False)

def archive_find(terms,page):
    words=[]
    for t in terms:
        name=norm(t)[:100]
        if name and name not in words:words.append(name)
    if not words:return [],False
    scope=' OR '.join('collection:'+x for x in sorted(COLLECTIONS))
    q='('+scope+') AND mediatype:movies AND format:"Archive BitTorrent" AND licenseurl:* AND title:('
    q+=' OR '.join('"'+x+'"' for x in words)+')'
    args={'q':q,'rows':36,'page':page,'fl[]':'identifier,creator,licenseurl,title,year,collection,downloads,description','sort[]':'downloads desc','output':'json'}
    j=get_json(C+'advancedsearch.php',args,9)['response']
    return j['docs'],page*36<j['numFound']

def strip_title(name):
    t=re.sub(r'^[\s“"«]+|[\s”"»]+$','',name.replace('_',' '))
    t=re.split(r'\s*(?:\(|\[)?\b(?:18[89]|19\d|20\d)\d\b|\s*[\[(](?:complete|restored|full movie|HD|remaster)',t,1,flags=re.I)[0].strip(' .-"“”«»(')
    return t if len(t)>1 else name

def english_titles(phrase):
    # Recover cross-language Archive queries when the main movie index is unavailable.
    j=get_json('https://ru.wikipedia.org/w/api.php',dict(format='json',action='query',generator='search',gsrlimit=7,
        gsrsearch='intitle:"'+phrase+'" фильм',prop='langlinks|description',lllang='en',lllimit=10),4)
    titles=[]
    for p in j.get('query',{}).get('pages',{}).values():
        if not p.get('langlinks') or 'фильм' not in (p['title']+' '+p.get('description','')).lower():continue
        titles.append(p['langlinks'][0]['*'].split(' (')[0])
    return titles[:3]

def channel():
    rows=[];start=0
    while start<500:
        j=get_json(B+'/api/v1/video-channels/blender_open_movies/videos',{'count':100,'start':start})
        for d in j['data']:
            if not BID.fullmatch(d.get('uuid','')) or d.get('nsfw') or d.get('isLive') or not d.get('isLocal'):continue
            if re.search(r'making of|teaser|trailer|behind the scenes',d['name'],re.I):continue
            rows.append(d)
        start+=len(j['data'])
        if not j['data'] or start>=j.get('total',0):break
    return rows

def match_blender(m,d):
    t=norm(d['name']);s=norm(m['en'])
    return t==s or t.startswith(s+' ') or (len(s)>=7 and s in t)

def bmovie(d):
    en=re.split(r'\s[-–]\s(?:Blender|Open Movie|Painterly)|\.\sOfficial Blender',d['name'],1,flags=re.I)[0].strip('"')
    day=date_of(d.get('originallyPublishedAt')) or date_of(d.get('publishedAt'))
    desc=sane(d.get('description'),350)
    return dict(id='b-'+d['uuid'],uuid=d['uuid'],en=en,ru=en,original=en,year=day[:4],date=day,age='',genres=['animation'],
        duration=int(d['duration']),source='Blender Studio',dr='Blender Studio',de='Blender Studio',se=desc,sr=desc,
        art='',thumbnail=d.get('previewPath',''),page=B+'/w/'+d['uuid'])

class Discovery:
    def __init__(self,archive_card):
        self.archive_card=archive_card
        self._channel=None
        self._when=0
        self._lock=threading.Lock()

    def blender(self):
        with self._lock:
            if self._channel is None or time.monotonic()-self._when>900:
                self._channel=channel()
                self._when=time.monotonic()
            return self._channel

    def search(self,query,page):
        page=max(1,min(500,int(page)))
        query=query.strip()[:85]
        q=norm(query)
        if not q:return [],False,[]
        yr=re.search(r'^(.*\D)\s+((?:18|19|20)\d\d)$',q)
        year=yr[2] if yr else ''
        stem=yr[1] if yr else q
        if stem=='генерал паровоз':stem='паровоз генерал'
        term=stem if yr or stem=='паровоз генерал' else query
        cine=POOL.submit(cine_titles,term)
        blend=POOL.submit(self.blender) if page==1 else None
        errors=[]
        keys=[stem]
        ru=bool(re.search('[а-я]',stem))
        request=None if ru else POOL.submit(archive_find,keys,page)
        hits=[]
        try:hits=cine.result(timeout=9)
        except Exception:errors.append('Cinemeta')
        labels=POOL.submit(localized,hits) if hits and page==1 else None
        if request is None:
            keys.extend(x['en'] for x in hits[:3])
            if not hits:
                try:keys.extend(english_titles(stem))
                except Exception:pass
            request=POOL.submit(archive_find,keys,page)
        studio=[]
        if blend:
            try:studio=blend.result(timeout=7)
            except Exception:errors.append('Blender Studio')
        docs=[];more=False
        try:docs,more=request.result(timeout=12)
        except Exception:errors.append('Internet Archive')
        if labels:
            try:
                translations=labels.result(timeout=4)
                try:intro=introductions(translations)
                except Exception:intro={}
                for m in hits:
                    label=translations.get((norm(m['en']),m['year']))
                    if label:
                        m.update(ru=label[0],sr=label[1])
                        m.update(intro.get(label[3],{}))
            except Exception:pass
        # The same release can have multiple Archive identifiers. Keep all verified editions.
        result=[];groups={}
        def add(m):
            ident=norm(m['en']),m['year']
            if m['year'] and ident in groups:
                old=groups[ident]
                if m.get('edition'):
                    old.setdefault('editions',[])
                    if m['edition'] not in old['editions']:old['editions'].append(m['edition'])
                    old['source']='Internet Archive'
                    old['page']=old.get('page') or m.get('page','')
                if m.get('imdb') and not old.get('imdb'):old['imdb']=m['imdb']
                if old['ru']==old['en'] and m['ru']!=m['en']:old['ru']=m['ru']
                return
            groups[ident]=m
            if m.get('edition'):m['editions']=[m['edition']]
            result.append(m)
        if page==1:
            for x in studio:
                if stem in norm(x['name']):add(bmovie(x))
            for m in hits:
                if norm(m['en'])=='the general' and m['year']=='1926':
                    m.update(ru='Паровоз «Генерал»',date='1926-12-31',
                             source='Internet Archive',edition='TheGeneral')
                add(m)
        for doc in docs:
            m=self.archive_card(doc)
            if not m:continue
            if not m['year'] and len([h for h in hits if norm(h['en'])==norm(m['en'])])==1:
                found=next(h for h in hits if norm(h['en'])==norm(m['en']))
                if found['year'] and found['year'] in m['se']:m['year']=found['year']
            add(m)
        if year:result=[x for x in result if x['year']==year]
        seen=set();unique=[]
        for m in result:
            if m['id'] not in seen:
                seen.add(m['id']);unique.append(m)
        def rank(m):
            tags=[norm(m[k]) for k in ('en','ru')]
            return 0 if stem in tags else 1 if any(t.startswith(stem) for t in tags) else 2 if any(stem in t for t in tags) else 3
        unique.sort(key=rank)
        return unique,more,errors

