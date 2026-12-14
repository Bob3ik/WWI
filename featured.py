"""Fetch the home catalog from Cinemeta for this session."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import random

from discovery import GENRES, TT, date_of, get_json, numeric_year, sane

HOME_LIMIT = 100
POPULAR_MOVIES = 'https://cinemeta-catalogs.strem.io/top/catalog/movie/top/'


def page(offset):
    return get_json(f'{POPULAR_MOVIES}skip={offset}.json',timeout=6).get('metas') or []


def discover(offset):
    offsets=range(offset,offset+150,50)
    with ThreadPoolExecutor(3,thread_name_prefix='home') as pool:
        batches=list(pool.map(page,offsets))
    exhausted=not all(batches)
    rows=[item for batch in batches for item in batch]
    today=date.today().isoformat()
    random.shuffle(rows)
    films={}
    for item in rows:
        if not isinstance(item,dict):continue
        ident=sane(item.get('imdb_id') or item.get('id'))
        name=sane(item.get('name'))
        year=numeric_year(item.get('releaseInfo') or item.get('year'))
        released=date_of(item.get('released'))
        if not TT.fullmatch(ident) or not name or not year or year>today[:4] or released>today:
            continue
        genres=list(dict.fromkeys(GENRES[g.lower()] for g in (item.get('genres') or []) if isinstance(g,str) and g.lower() in GENRES))
        if ident not in films:
            films[ident]=dict(id=ident,imdb=ident,ru=name,en=name,original=name,year=year,
                              date=released,age='',genres=genres,sr='',se='',dr='',de='',art='',
                              source='Cinemeta',duration=0,info=True)
    return films,exhausted
