"""Verify audio streams and prepare a local, browser-compatible copy."""
import json
import re
import struct
import subprocess
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from discovery import TT, norm
from get_media_tools import BIN, ensure_media_tools
from releases import russian_audio_kind

SUBTITLES = 'https://opensubtitles-v3.strem.io/subtitles/movie/'
SUB_HOST = re.compile(r'subs\d+\.strem\.io')
RU = {'ru','rus','russian','русский','рус'}
EN = {'en','eng','english','английский'}
LANG = {
    'Russian':RU,'English':EN,'French':{'fr','fra','fre','french'},'Italian':{'it','ita','italian'},
    'Spanish':{'es','spa','spanish'},'German':{'de','deu','ger','german'},'Japanese':{'ja','jpn','japanese'},
    'Korean':{'ko','kor','korean'},'Chinese':{'zh','zho','chi','cmn','yue','chinese'},'Hindi':{'hi','hin','hindi'},
    'Portuguese':{'pt','por','portuguese'},'Ukrainian':{'uk','ukr','ukrainian'},'Swedish':{'sv','swe','swedish'},
    'Polish':{'pl','pol','polish'},'Danish':{'da','dan','danish'},'Dutch':{'nl','nld','dut','dutch'},
    'Turkish':{'tr','tur','turkish'},'Tamil':{'ta','tam','tamil'},'Telugu':{'te','tel','telugu'},
    'Arabic':{'ar','ara','arabic'},'Persian':{'fa','fas','per','persian'},
}
TEXT = {'subrip','srt','ass','ssa','webvtt','mov_text','text'}


class MediaError(Exception):
    pass


def inspect(path):
    try:
        ensure_media_tools()
    except Exception as exc:
        raise MediaError('media_setup') from exc
    command = [str(BIN/'ffprobe.exe'),'-v','error','-protocol_whitelist','file',
               '-show_entries','stream=index,codec_type,codec_name,width,height,pix_fmt:stream_disposition:stream_tags=language,title:format=duration',
               '-of','json',str(path)]
    result = subprocess.run(command, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise MediaError('media')
    return json.loads(result.stdout.decode('utf-8','replace'))


def stream_language(stream):
    tags = stream.get('tags', {})
    raw = norm(tags.get('language'))
    if raw and raw not in ('und','unknown'):
        return raw.split()[0]
    title = set(norm(tags.get('title','')).split())
    for names in LANG.values():
        hits = title.intersection(names)
        if hits:
            return min(hits,key=len)
    return ''


def is_commentary(stream):
    return stream.get('disposition',{}).get('comment',0) or re.search(r'commentary|комментарии|аудиодескр',
                    stream.get('tags',{}).get('title',''),re.I)


def audio_for(streams, mode, language, release):
    tracks = [stream for stream in streams if stream['codec_type']=='audio' and not is_commentary(stream)]
    if not tracks:
        if mode=='ru':
            raise MediaError('audio')
        return None
    target = RU if mode=='ru' else LANG.get(language,set())
    if mode!='ru':
        original = next((s for s in tracks if s.get('disposition',{}).get('original') or
            re.search(r'\boriginal\b|оригинал',s.get('tags',{}).get('title',''),re.I)),None)
        if original:
            return original
    matching = [s for s in tracks if stream_language(s) in target]
    if mode=='ru' and matching:
        preference = {'official':0,'dub':1,'mixed':2,'':2,'voiceover':3,'unofficial':4}
        return min(matching,key=lambda s: preference[russian_audio_kind(s.get('tags',{}).get('title',''))])
    match = next(iter(matching),None)
    if match is not None:
        return match
    if mode=='ru':
        if len(tracks)==1 and not stream_language(tracks[0]):
            if release.get('audio_ru') and not release.get('audio_original') or language=='Russian' and release.get('provider')=='YTS':
                return tracks[0]
        raise MediaError('audio')
    foreign = [s for s in tracks if stream_language(s) and stream_language(s) not in RU]
    if not language and len(foreign)==1:
        return foreign[0]
    if len(tracks)==1 and (not stream_language(tracks[0]) or not target or release.get('provider')=='YTS'):
        if stream_language(tracks[0]) not in RU or language=='Russian' or not release:
            return tracks[0]
    if not release:
        return tracks[0]
    raise MediaError('audio')


def exact_match(path, imdb, filename):
    if not TT.fullmatch(imdb) or path.stat().st_size<131072:
        return None
    size = path.stat().st_size
    with path.open('rb') as video:
        checksum = size + sum(struct.unpack('<8192Q',video.read(65536)))
        video.seek(-65536,2)
        checksum += sum(struct.unpack('<8192Q',video.read(65536)))
    vh = '%016x' % (checksum & ((1<<64)-1))
    url = SUBTITLES+imdb+'/videoHash='+vh+'&videoSize='+str(size)+'&filename='+quote(filename,safe='')+'.json'
    try:
        r = requests.get(url,timeout=(4,9),allow_redirects=False)
        r.raise_for_status()
        for row in r.json().get('subtitles',[]):
            if row.get('lang') not in RU:
                continue
            exact = row.get('m')=='h'
            filetag = Path(row.get('subtitleFileName','')).stem
            if len(filetag)>12 and norm(filetag)==norm(Path(filename).stem):
                exact=True
            u = urlsplit(row.get('url',''))
            if not exact or u.scheme!='https' or not SUB_HOST.fullmatch(u.hostname or '') or u.username or u.port not in (443,None):
                continue
            with requests.get(u.geturl(),timeout=(4,9),allow_redirects=False,stream=True) as response:
                if response.status_code!=200:
                    continue
                data=bytearray()
                for block in response.iter_content(16384):
                    data.extend(block)
                    if len(data)>2000000:
                        break
                if len(data)>2000000:
                    continue
            try:
                txt=bytes(data).decode('utf-8-sig')
            except UnicodeDecodeError:
                txt=bytes(data).decode('cp1251')
            if re.search(r'\d\d:\d\d:\d\d[.,]\d{3}\s+-->',txt):
                return txt
    except (ValueError,TypeError,OSError,requests.RequestException):
        pass
    return None


def ffmpeg(args, stop, log_path):
    base = [str(BIN/'ffmpeg.exe'),'-hide_banner','-loglevel','error','-nostdin','-y']
    with log_path.open('ab') as log:
        proc = subprocess.Popen(base+args,stdout=subprocess.DEVNULL,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        while proc.poll() is None:
            if stop.wait(.32):
                proc.terminate()
                proc.wait()
                raise InterruptedError()
    return proc.returncode==0


def prepare(source, temp, movie, variant, mode, stop):
    """Select the actual audio, copy compatible video unchanged and export a UTF-8 subtitle when requested."""
    media = inspect(source)
    streams = media.get('streams',[])
    vid = next((s for s in streams if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic')),None)
    if not vid:
        raise MediaError('media')
    mag = variant if variant.get('magnet') else {}
    language = movie.get('audio_language','')
    audio = audio_for(streams,mode,language,mag)
    output = temp/'wwc-player.mp4'
    captions = None
    bitmap = None
    log = temp/'media-preparation.log'
    if mode=='subs':
        subs = next((s for s in streams if s['codec_type']=='subtitle' and s['codec_name'] in TEXT and
                    stream_language(s) in RU and not s.get('disposition',{}).get('forced',0)),None)
        subtitle = temp/'wwc-captions.vtt'
        if subs:
            ok = ffmpeg(['-protocol_whitelist','file','-i',str(source),'-map',f'0:{subs["index"]}','-c:s','webvtt',str(subtitle)],stop,log)
            if ok and subtitle.stat().st_size>30:
                captions = subtitle
        if not captions:
            bitmap = next((s for s in streams if s['codec_type']=='subtitle' and s['codec_name'] in ('hdmv_pgs_subtitle','dvd_subtitle','dvb_subtitle') and stream_language(s) in RU and not s.get('disposition',{}).get('forced',0)),None)
        if not captions and not bitmap:
            external = exact_match(source,variant.get('imdb',movie.get('imdb','')),variant.get('filename') or source.name)
            if external:
                srt = temp/'wwc-caption-source.srt'
                srt.write_text(external,'utf-8')
                if ffmpeg(['-protocol_whitelist','file','-i',str(srt),'-c:s','webvtt',str(subtitle)],stop,log):
                    captions = subtitle
        if not captions and not bitmap:
            raise MediaError('subs')
    if not mag and mode=='original':
        return source,captions,vid
    args=['-protocol_whitelist','file','-i',str(source),'-map_metadata','-1','-map_chapters','-1']
    scale='scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p'
    if bitmap:
        graph=f'[0:{vid["index"]}][0:{bitmap["index"]}]overlay,{scale}[out]'
        args+=['-filter_complex',graph,'-map','[out]']
    else:
        args+=['-map',f'0:{vid["index"]}']
    if audio:
        args+=['-map',f'0:{audio["index"]}','-c:a','aac','-b:a','192k','-ac','2',
               '-metadata:s:a:0','language='+('rus' if mode=='ru' else stream_language(audio) or 'und')]
    copying = bitmap is None and vid.get('codec_name') in ('h264','av1') and vid.get('pix_fmt') in ('yuv420p','yuvj420p','yuv420p10le')
    if vid.get('codec_name')=='h264' and vid.get('pix_fmt')=='yuv420p10le':
        copying=False
    def output_args(codec):
        return args+codec+['-sn','-dn','-movflags','+faststart',str(output)]
    ok = copying and ffmpeg(output_args(['-c:v','copy']),stop,log)
    if not ok:
        codec=['-c:v','libx264','-preset','veryfast','-crf','20']
        if not bitmap:
            codec+=['-vf',scale]
        if not ffmpeg(output_args(codec),stop,log):
            raise MediaError('media')
    if output.stat().st_size<4096:
        raise MediaError('media')
    return output,captions,vid
