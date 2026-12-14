"""Torrent release discovery and validation before downloading media."""
import concurrent.futures
import re
import threading
import time
from pathlib import PureWindowsPath
from unicodedata import normalize

import libtorrent as lt
import requests

from discovery import TT, CM, norm, get_json

INDEX = 'https://torrentio.strem.fun/stream/movie/'
TRACKERS = (
    'udp://tracker.opentrackr.org:1337/announce',
    'http://tracker.opentrackr.org:1337/announce',
    'udp://open.stealth.si:80/announce',
    'udp://tracker.torrent.eu.org:451/announce',
    'udp://exodus.desync.com:6969/announce',
    'udp://open.demonii.com:1337/announce',
    'udp://explodie.org:6969/announce',
    'udp://open.tracker.cl:1337/announce',
    'http://bt.t-ru.org/ann?magnet',
    'http://bt2.t-ru.org/ann?magnet',
    'http://bt3.t-ru.org/ann?magnet',
    'http://bt4.t-ru.org/ann?magnet',
)
POOL = concurrent.futures.ThreadPoolExecutor(8, thread_name_prefix='release')
SUFFIXES = {'.mp4', '.mkv', '.m4v', '.avi', '.mov', '.webm'}
HASH = re.compile(r'[a-f0-9]{40}')
BAD_NAME = re.compile(r'(?i)(?:camrip|\b(?:cam|hdcam|telesync|telecine|tsrip|workprint)\b)')
VIDEO_MIN = 5 * 1024**2
VIDEO_MAX = 80 * 1024**3

BUNDLE_TITLES = re.compile(
    r'\b(?:dilogy|duology|trilogy|tetralogy|quadrilogy|pentalogy|hexalogy|heptalogy|octalogy)(?!\s+of\b)\b'
    r'|\b(?:movie\s+pack|film\s+pack|box\s*set|complete\s+(?:saga|series|collection)|anthology\s+collection)\b'
    r'|(?:^|\W)\[\s*pack\s*\]'
    r'|\b(?:ди|три|тетра|квадро|квадри|пента|гекса|гепта|окта)логи[яиєюй]\b'
    r'|\b(?:все\s+(?:части|фильмы)|сборник\s+фильмов|киноколлекция|киносага|антологи[яиєюй]|цикл\s+фильмов)\b'
    r'|\b[2-9]\s*(?:movies?|films?|фильмов|фильма)\b'
    r'|\b(?:parts?|част[ьи])\s+[1-9]\s*(?:-|–|—|…|to|по)\s*[2-9]\b'
    r'|[\[(]\s*[1-9]\s*(?:-|–|—|…|,|\+)\s*[2-9]\s*[\])]', re.I
)
RELEASE_YEARS = re.compile(
    r'\b((?:18|19|20)\d{2})\s*(?:–|—|-|…|/|\+|,|\s)\s*((?:18|19|20)\d{2})\b'
)
COLLECTION = re.compile(r'\b(?:collection|коллекци[яию])\b',re.I)
COLLECTION_EDITION = re.compile(r'\b(?:the|criterion|masters of cinema)\s+collection\b',re.I)
EXTRAS = re.compile(
    r'^(?:samples?|trailers?|extras?|bonus(?:es)?|featurettes?|deleted scenes|making of|behind the scenes|'
    r'бонусы?|дополнения|трейлеры?|доп(?:олнительные)? материалы)(?: |$)'
)


class BundleError(ValueError):
    """The torrent includes a set of films rather than an individual film."""


def is_bundle(name):
    spaced = name.replace('_',' ').replace('.',' ')
    if BUNDLE_TITLES.search(spaced):
        return True
    if COLLECTION.search(spaced) and not COLLECTION_EDITION.search(spaced):
        return True
    return any(first!=last for first,last in RELEASE_YEARS.findall(spaced))


def is_extra(path):
    return any(EXTRAS.search(norm(part)) for part in (*path.parts[:-1],path.stem)) or bool(re.search(
        r'\b(?:sample|trailer|трейлер)\b',norm(path.stem)
    ))


def lookup_id(movie):
    imdb = movie.get('imdb', '')
    if TT.fullmatch(imdb):
        return imdb
    query = requests.utils.quote(movie['en'], safe='')
    rows = get_json(CM+'catalog/movie/top/search='+query+'.json').get('metas', [])
    for row in rows:
        key = row.get('id', '')
        if TT.fullmatch(key) and norm(row.get('name')) == norm(movie['en']) and row.get('releaseInfo') == movie['year']:
            return key
    return ''


def sizes(value, unit):
    return int(float(value.replace(',', '.')) * 1024**{'MB':1,'GB':2,'TB':3}[unit] * 1024)


def russian_audio_kind(*labels):
    text = ' | '.join(label.replace('_', ' ') for label in labels)
    dub = re.search(r'\b(?:dub|dubbed|dubbing)\b|дубляж|дублиров', text, re.I)
    if re.search(r'\b(?:fan[ .-]?(?:dub|voice[ -]?over)|unofficial(?:[ .-]+(?:dub|audio))?|любительск\w*|не[ -]?официальн\w*|фандаб\w*)\b', text, re.I):
        return 'unofficial'
    if re.search(r'\b(?:[2-9]?(?:mvo|dvo|avo)|voice[ -]?over)\b|закадров|многоголос|двухголос|одноголос|авторск[а-я]+\s+(?:перевод|озвуч)', text, re.I):
        return 'mixed' if dub else 'voiceover'
    if dub:
        if re.search(r'\bofficial[ .-]+(?:rus(?:sian)?[ .-]+)?(?:dub|dubbing)\b|официальн[а-я]+\s+(?:русск[а-я]+\s+)?дубляж|дубляж[\s(]+официальн', text, re.I):
            return 'official'
        return 'dub'
    return ''


def release_height(*labels):
    for label in labels:
        label = label.replace('_', ' ')
        match = re.search(r'\b(?:4320|2160|1440|1080|720|576|540|480|360|240)[pi]\b|\b\d{3,5}\s*[x×]\s*\d{3,5}\b|\b(?:8k|4k|uhd)\b', label, re.I)
        if not match:
            continue
        value = match[0].lower()
        if value in ('8k', '4k', 'uhd'):
            return 4320 if value == '8k' else 2160
        dims = re.split(r'[x×]', value)
        if len(dims) == 2:
            return int(dims[1])
        return int(value[:-1])
    return 0


def parse_release(row):
    title = row.get('title', '')
    match = re.search(r'👤\s*([\d,]+)\s*💾\s*(\d+(?:[.,]\d+)?)\s*(MB|GB|TB)\s*⚙️\s*(Rutracker|Rutor|YTS)\s*(.*)$', title, re.S)
    h = row.get('infoHash', '').lower()
    if not match or not HASH.fullmatch(h) or BAD_NAME.search(title):
        return None
    if is_bundle(title[:match.start()]):
        return None
    seed = int(match[1].replace(',', ''))
    size = sizes(match[2], match[3])
    if not seed or not VIDEO_MIN <= size <= VIDEO_MAX:
        return None
    info = row.get('behaviorHints', {}) or {}
    filename = info.get('filename', '')
    if filename and (PureWindowsPath(filename).suffix.lower() not in SUFFIXES or is_bundle(filename)):
        return None
    position = row.get('fileIdx')
    if not isinstance(position, int): position = None
    name = title.splitlines()[0][:450]
    tag = match[5]
    description = name.replace('_', ' ')
    audio_text = re.split(r'\bsub(?:title|titles|s)?\b|субтитры', description, maxsplit=1, flags=re.I)[0]
    filename_audio = re.split(r'\bsub(?:title|titles|s)?\b|субтитры', filename.replace('_', ' '), maxsplit=1, flags=re.I)[0]
    dubbing = russian_audio_kind(audio_text, filename_audio)
    russian = '🇷🇺' in tag or bool(re.search(r'\b(?:rus|russian)\b|русск[а-я]+\s+(?:звук|озвуч|перевод)', audio_text, re.I))
    if match[4] in ('Rutracker', 'Rutor') and dubbing:
        russian = True
    original = match[4]=='YTS' or '🇬🇧' in tag or bool(re.search(r'\borig(?:inal)?\b|\beng\b|оригинал', audio_text, re.I))
    subtitles = bool(re.search(r'(?:\bsub(?:s|titles)?\b|субтитры)[^+]*?(?:\brus(?:sian)?\b|рус|🇷🇺)', name, re.I))
    height = release_height(name, filename, row.get('name', ''))
    hard_subs = bool(re.search(r'\b(?:hard[ .-]?sub(?:s|bed|titles)?|(?:kor|jpn|chi|chs|cht|hc)[ .-]?subs?)\b|\b(?:hardcoded|burned[ .-]in)[^|/]{0,24}\bsub(?:s|titles)\b|\bhc(?=[ .-]*(?:web|hdrip|\d{3,4}p))|(?:вшит|впечатан|несъ[её]мн)[а-я]*\s+субтитр',
                               description+' | '+filename.replace('_', ' '), re.I))
    return dict(name=filename or name, release=name, provider=match[4], hash=h, tor=h+'.torrent',
                index=position, filename=filename, size=size, seeders=seed, w=0, h=height,
                label=f'{height}p' if height else 'Video', magnet=True, audio_ru=russian,
                audio_original=original or not russian, sub_ru=subtitles,
                original_hint=original, dubbing=dubbing if russian else '', hard_subs=hard_subs,
                hdr=bool(re.search(r'\bHDR|Dolby Vision',name,re.I)))


class ReleaseIndex:
    def __init__(self):
        self.cache = {}
        self.lock = threading.Lock()
        self.pending = {}

    def _fetch(self, imdb):
        source = get_json(INDEX+imdb+'.json',timeout=6)
        unique = {}
        for row in source.get('streams', []):
            value = parse_release(row)
            if value:
                key = value['hash'], value['index']
                if key not in unique or value['seeders']>unique[key]['seeders']:
                    unique[key] = value
        def quality(v):
            # Well-seeded SDR 1080p is the most useful default for older hardware.
            return (not bool(v['filename']), v['hdr'], not 720<=v['h']<=1080, v['size']>12*1024**3, -v['seeders'], -v['h'])
        rows = sorted(unique.values(), key=quality)
        with self.lock:
            self.cache[imdb] = time.monotonic(), rows
            if len(self.cache)>180:
                self.cache.pop(min(self.cache,key=lambda k:self.cache[k][0]),None)
        return rows

    def request(self, imdb):
        with self.lock:
            cached = self.cache.get(imdb)
            if cached and time.monotonic()-cached[0]<600:
                out = concurrent.futures.Future()
                out.set_result(cached[1])
                return out
            current = self.pending.get(imdb)
            if current and not current.done():
                return current
            for key, future in list(self.pending.items()):
                if future.done():
                    self.pending.pop(key, None)
            current = POOL.submit(self._fetch, imdb)
            self.pending[imdb] = current
            return current

    def variants(self, imdb):
        return [dict(v, imdb=imdb) for v in self.request(imdb).result(timeout=12)]


def magnet_params(variant, temp):
    if is_bundle(variant.get('release','')) or is_bundle(variant.get('filename','')):
        raise BundleError()
    params = lt.parse_magnet_uri('magnet:?xt=urn:btih:'+variant['hash'])
    params.save_path = str(temp)
    params.trackers = list(TRACKERS)
    params.tracker_tiers = list(range(len(TRACKERS)))
    params.flags |= lt.torrent_flags.upload_mode | lt.torrent_flags.default_dont_download
    params.flags &= ~(lt.torrent_flags.paused | lt.torrent_flags.auto_managed)
    return params


def verified_file(info, variant, temp):
    if str(info.info_hashes().v1) != variant['hash'] or info.num_files()>2500:
        raise ValueError('infohash or count')
    raw = lt.bdecode(info.info_section())
    if not isinstance(raw,dict) or any(b'l' in f.get(b'attr', b'') or b'symlink path' in f for f in raw.get(b'files', [raw])):
        raise ValueError('symlink')
    files = info.files()
    movies = []
    for i in range(info.num_files()):
        path = PureWindowsPath(files.file_path(i))
        if path.anchor or any(part in ('..','.') or len(part)>180 or re.search(r'[:<>|?*"\x00-\x1f]', part) or PureWindowsPath(part).is_reserved() for part in path.parts):
            raise ValueError('unsafe file path')
        size = files.file_size(i)

        if path.suffix.lower() in SUFFIXES and size>=VIDEO_MIN and not is_extra(path):
            movies.append((i,path,size))
    if len(movies)>1 or is_bundle(info.name()):
        raise BundleError()
    if not movies:
        raise ValueError('no main video file')
    i,path,size = movies[0]
    if size>VIDEO_MAX:
        raise ValueError('video size')
    filename = variant.get('filename','')
    # Torrentio can refer to a numeric file index that was calculated before a torrent was reindexed.
    # Require the declared name when present. Without a declaration there must be just one main video.
    if filename and normalize('NFC',path.name).casefold()!=normalize('NFC',PureWindowsPath(filename).name).casefold():
        raise ValueError('video does not match the listed release')
    src = (temp/path).resolve()
    if not src.is_relative_to(temp.resolve()):
        raise ValueError('outside staging folder')
    priorities = [0]*info.num_files()
    priorities[i] = 4
    return src, size, priorities
