"""Serve verified torrent ranges on demand for online playback."""
from collections import OrderedDict
import json
import math
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time

import libtorrent as lt

from media_tracks import BIN, RU, TEXT, audio_for, stream_language

INPUT_FORMATS='matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi'
INPUT_OPTIONS=['-rw_timeout','85000000','-protocol_whitelist','http,tcp','-format_whitelist',INPUT_FORMATS]
FULL_PROBE=['-analyzeduration','2500000','-probesize','2000000']
BITMAP={'hdmv_pgs_subtitle','dvd_subtitle','dvb_subtitle'}


class StreamError(Exception):
    pass


class Preview:
    def __init__(self,engine,mid,job,mode):
        self.engine=engine
        self.mid=mid
        self.job=job
        self.mode=mode
        self.token=secrets.token_urlsafe(21)
        self.closed=False
        self.handle=None
        self.file=None
        self.offset=0
        self.size=0
        self.piece_length=0
        self.condition=threading.Condition(engine.lock)
        self.requested={}
        self.pieces=OrderedDict()
        self.processes={}
        self.segment=0
        self.probe_lock=threading.Lock()
        self.media=None

    def wait_for_file(self):
        deadline=time.monotonic()+80
        with self.condition:
            while not self.closed:
                h=self.engine.handles.get(self.mid)
                raw=self.job.get('source')
                if self.file and (self.job.get('stream_complete') or h==self.handle):
                    return
                if raw and self.job.get('stream_complete'):
                    self.file=Path(raw)
                    self.size=self.job.get('download_size',self.job['v']['size'])
                    return
                if raw and h and self.mid not in self.engine.pending_priorities:
                    info=h.torrent_file()
                    if info:
                        self.file=Path(raw)
                        layout=info.files()
                        stage=Path(self.job['tmp'])
                        for index in range(info.num_files()):
                            path=(stage/layout.file_path(index)).resolve()
                            if path==self.file:
                                self.handle=h
                                self.offset=layout.file_offset(index)
                                self.size=layout.file_size(index)
                                self.piece_length=info.piece_length()
                                return
                        raise StreamError('file missing from torrent')
                if self.job['status']!='active' or self.engine._job(self.mid) is not self.job or time.monotonic()>deadline:
                    break
                self.condition.wait(.1)
        raise StreamError('download unavailable')

    def accept_piece(self,alert):
        if self.handle!=alert.handle or alert.piece not in self.requested:
            return
        buffer=alert.buffer if not alert.error.value() else None
        if buffer:
            self.pieces[alert.piece]=bytes(buffer)
            while len(self.pieces)>24:
                self.pieces.popitem(last=False)
        self.requested.pop(alert.piece,None)
        self.condition.notify_all()

    def begin_segment(self,segment):
        with self.condition:
            if segment<self.segment or self.closed:raise StreamError('preview replaced')
            if segment>self.segment:
                self.segment=segment
                for process,part in self.processes.items():
                    if part is not None and part<segment and process.poll() is None:process.terminate()
                self.condition.notify_all()

    def read(self,position,count,end,segment):
        deadline=time.monotonic()+65
        with self.condition:
            while not self.closed:
                if segment is not None and segment!=self.segment:raise StreamError('preview replaced')
                if self.job.get('stream_complete'):
                    break
                if self.engine.handles.get(self.mid)!=self.handle or self.job.get('status')!='active':
                    raise StreamError('download paused')
                piece,offset=divmod(self.offset+position,self.piece_length)
                data=self.pieces.get(piece)
                if data:
                    self.pieces.move_to_end(piece)
                    return data[offset:offset+count]
                now=time.monotonic()
                if now-self.requested.get(piece,0)>.8:
                    last=min((self.offset+end)//self.piece_length,piece+15,
                             piece+max(0,2*1024**2//self.piece_length-1))
                    for ahead in range(piece,last+1):
                        if ahead in self.pieces or now-self.requested.get(ahead,0)<=.8:
                            continue
                        self.requested[ahead]=now
                        if self.handle.have_piece(ahead):
                            self.handle.read_piece(ahead)
                        else:
                            self.handle.piece_priority(ahead,4)
                            self.handle.set_piece_deadline(ahead,(ahead-piece)*80,lt.torrent_handle.alert_when_available)
                if now>deadline:
                    raise StreamError('piece timed out')
                self.condition.wait(.35)
            else:
                raise StreamError('preview closed')
            source=self.file
        with source.open('rb') as file:
            file.seek(position)
            return file.read(count)

    def serve_source(self,handler,head=False,segment=None):
        self.wait_for_file()
        start,end=0,self.size-1
        requested=handler.headers.get('Range','')
        match=re.fullmatch(r'bytes=(\d*)-(\d*)',requested)
        if requested and (not match or not any(match.groups())):
            handler.send_error(416)
            return
        if match:
            if match[1]:
                start=int(match[1])
                if match[2]:end=min(end,int(match[2]))
            else:
                start=max(0,self.size-int(match[2]))
        if start>end:
            handler.send_response(416)
            handler.send_header('Content-Range',f'bytes */{self.size}')
            handler.end_headers()
            return
        handler.send_response(206 if match else 200)
        handler.send_header('Content-Type','application/octet-stream')
        handler.send_header('Accept-Ranges','bytes')
        handler.send_header('Content-Length',str(end-start+1))
        handler.send_header('Cache-Control','no-store')
        if match:handler.send_header('Content-Range',f'bytes {start}-{end}/{self.size}')
        handler.end_headers()
        if head:return
        while start<=end:
            try:data=self.read(start,min(131072,end-start+1),end,segment)
            except (StreamError,OSError):return
            if not data:return
            handler.wfile.write(data)
            start+=len(data)

    def spawn(self,command,segment=None):
        with self.condition:
            if self.closed or segment is not None and segment!=self.segment:
                raise StreamError('preview replaced')
            process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            self.processes[process]=segment
            return process

    def forget_process(self,process):
        with self.condition:
            self.processes.pop(process,None)
        if process.poll() is None:process.terminate()
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        if process.stdout:process.stdout.close()
        if process.stderr:process.stderr.close()

    def probe(self,url,segment,options):
        command=[str(BIN/'ffprobe.exe'),'-v','error',*INPUT_OPTIONS,*options,'-show_entries',
                 'format=duration,format_name:stream=index,codec_type,codec_name,width,height,sample_rate:stream_disposition:stream_tags=language,title',
                 '-of','json',url]
        process=self.spawn(command,segment)
        try:
            output,_=process.communicate(timeout=90)
            if process.returncode==0:
                return json.loads(output)
        finally:
            self.forget_process(process)
        return {}

    def get_media(self,url,segment):
        with self.probe_lock:
            if self.media is None:
                media=self.probe(url,segment,['-nofind_stream_info'])
                streams=media.get('streams',[])
                formats=media.get('format',{}).get('format_name','').split(',')
                header_video=any(s.get('width') and s.get('height') and s.get('codec_name') and
                                 not s.get('disposition',{}).get('attached_pic') for s in streams if s['codec_type']=='video')
                header_audio=all(s.get('codec_name') and s.get('sample_rate') not in (None,'0','N/A')
                                 for s in streams if s['codec_type']=='audio')
                quick=bool(set(formats)&{'matroska','mov'}) and header_video and header_audio
                if not quick:
                    media=self.probe(url,segment,FULL_PROBE)
                if not media.get('streams'):
                    raise StreamError('Unable to read media streams')
                self.media=media,quick
            return self.media

    def serve_output(self,handler,url,subtitles,start,segment):
        url+='?part='+str(segment)
        media,quick=self.get_media(url,segment)
        streams=media['streams']
        try:duration=float(media.get('format',{}).get('duration',0))
        except (ValueError,TypeError):duration=0
        if not math.isfinite(duration) or not 0<duration<=86400:
            duration=self.job['m'].get('duration') or 0
        if duration and start>=duration:
            start=0
        mode=self.mode
        vid=next((s for s in streams if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic')),None)
        if not vid:
            raise StreamError('no video track')
        sub=next((s for s in streams if mode=='subs' and s['codec_type']=='subtitle' and stream_language(s) in RU
                  and not s.get('disposition',{}).get('forced')),None)
        output=[]
        if subtitles:
            if not sub or sub['codec_name'] not in TEXT:
                handler.send_error(404)
                return
            output+=['-map',f'0:{sub["index"]}','-c:s','srt','-f','srt','-flush_packets','1','pipe:1']
        else:
            mag=self.job['v'] if self.job['v'].get('magnet') else {}
            audio=audio_for(streams,mode,self.job['m'].get('audio_language',''),mag)
            scale="scale='min(iw,1280)':'min(ih,720)':force_original_aspect_ratio=decrease:force_divisible_by=2,fps=30,format=yuv420p"
            if sub and sub['codec_name'] in BITMAP:
                graph=f'[0:{vid["index"]}][0:{sub["index"]}]overlay,{scale}[out]'
                output+=['-filter_complex',graph,'-map','[out]']
            else:
                output+=['-map',f'0:{vid["index"]}','-vf',scale]
            if audio:
                output+=['-map',f'0:{audio["index"]}','-c:a','aac','-b:a','128k','-ac','2']
            output+=['-c:v','libx264','-preset','veryfast','-tune','zerolatency','-profile:v','baseline',
                      '-level','3.1','-crf','22','-g','24','-sc_threshold','0','-sn','-dn',
                      '-movflags','+frag_keyframe+empty_moov+default_base_moof',
                      '-frag_duration','400000',
                      '-f','mp4','-flush_packets','1','pipe:1']
        command=[str(BIN/'ffmpeg.exe'),'-hide_banner','-v','error','-nostdin',*INPUT_OPTIONS]
        seek=['-ss',str(start)] if start else []
        if quick and not start:
            process=self.spawn(command+['-nofind_stream_info','-threads','2','-i',url]+output,segment)
            first=self.first_output(process,subtitles)
            if not first:
                self.forget_process(process)
        else:
            first=b''
        if not first:
            process=self.spawn(command+FULL_PROBE+seek+['-i',url]+output,segment)
            first=self.first_output(process,subtitles)
        try:
            if not first:
                raise StreamError('preview output unavailable')
            handler.protocol_version='HTTP/1.1'
            handler.send_response(200)
            handler.send_header('Transfer-Encoding','chunked')
            handler.send_header('Content-Type','text/plain; charset=utf-8' if subtitles else 'video/mp4')
            handler.send_header('Connection','close')
            if not subtitles:
                handler.send_header('X-WWI-Audio','yes' if audio else 'no')
                handler.send_header('X-WWI-Duration',str(duration))
                handler.send_header('X-WWI-Start',str(start))
                handler.send_header('X-WWI-Captions','none' if not sub else 'text' if sub['codec_name'] in TEXT else 'burned')
            handler.send_header('Cache-Control','no-store')
            handler.end_headers()
            handler.close_connection=True
            data=first
            while data and not self.closed:
                handler.wfile.write(f'{len(data):x}\r\n'.encode()+data+b'\r\n')
                data=process.stdout.read1(65536)
            if not self.closed and process.wait(timeout=5)==0:
                handler.wfile.write(b'0\r\n\r\n')
        finally:
            self.forget_process(process)

    @staticmethod
    def first_output(process,subtitles):
        data=process.stdout.read1(65536)
        # An MP4 initialization header can be emitted even if decoding fails.
        # Wait for the first media fragment so a retry can still use the full probe.
        while data and not subtitles and b'moof' not in data and len(data)<1024**2:
            chunk=process.stdout.read1(65536)
            if not chunk:
                return b''
            data+=chunk
        return data

    def stop(self):
        with self.condition:
            self.closed=True
            if self.handle and self.handle.is_valid():
                for index in self.requested:
                    self.handle.reset_piece_deadline(index)
            for process in list(self.processes):
                if process.poll() is None:process.terminate()
            self.pieces.clear()
            self.requested.clear()
            self.condition.notify_all()
