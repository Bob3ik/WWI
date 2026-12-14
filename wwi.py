"""WWI desktop shell. The UI and video endpoint are restricted to this instance."""
import base64
import ctypes
import os
import sys
import re
import secrets
import logging
import mimetypes
import threading
import subprocess
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
import webview
from engine import Engine
from streaming import StreamError
from media_tracks import BIN, MediaError
from get_media_tools import ensure_media_tools, media_tools_present
from catalog import ROOT, public, safe_image, C

ASSETS=ROOT/'assets'
TYPES={'.mp4':'video/mp4','.m4v':'video/mp4','.webm':'video/webm','.mov':'video/mp4','.mkv':'video/x-matroska',
       '.css':'text/css','.html':'text/html','.js':'application/javascript','.ttf':'font/ttf','.svg':'image/svg+xml','.webp':'image/webp','.ico':'image/x-icon','.vtt':'text/vtt; charset=utf-8'}
def serve(engine):
    prefix='/'+secrets.token_urlsafe(27)+'/'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_HEAD(self):self.do_GET(True)
        def do_GET(self,head=False):
            if self.headers.get('Host')!=host or not self.path.startswith(prefix):
                return self.send_error(404)
            request=urlsplit(self.path[len(prefix):])
            key=unquote(request.path) or 'index.html'
            try:
                if key.startswith(('torrent/','stream/','streamsub/')):
                    path_type,token=key.split('/',1)
                    preview=engine.preview
                    if not preview or preview.token!=token:
                        return self.send_error(404)
                    args=parse_qs(request.query)
                    part=args.get('part',[''])[0]
                    segment=int(part) if re.fullmatch(r'\d{1,8}',part) else None
                    if path_type=='torrent':
                        return preview.serve_source(self,head,segment)
                    if segment is None:return self.send_error(400)
                    if head:
                        return self.send_error(405)
                    raw=args.get('start',['0'])[0]
                    if not re.fullmatch(r'\d{1,5}(?:\.\d{1,3})?',raw) or float(raw)>86400:
                        return self.send_error(400)
                    if path_type=='stream':preview.begin_segment(segment)
                    return preview.serve_output(self,'http://'+host+prefix+'torrent/'+token,
                                                path_type=='streamsub',float(raw),segment)
                if key.startswith('thumb/'):
                    mid=key[6:]
                    try:typ,b=engine.cat.thumbnail(mid)
                    except (ValueError,OSError,LookupError):
                        record=engine.library.get(mid)
                        if not record:raise
                        cache=engine.home/'posters'/mid
                        if not re.fullmatch(r'[a-zA-Z0-9._-]{1,120}',mid) or mid in ('.','..'):raise ValueError()
                        if cache.is_file():
                            typ,b=safe_image(cache.read_bytes())
                        else:
                            if not media_tools_present():return self.send_error(404)
                            args=[str(BIN/'ffmpeg.exe'),'-v','error','-nostdin','-ss','1','-i',record['path'],
                                  '-frames:v','1','-vf','scale=240:-2','-f','mjpeg','pipe:1']
                            pic=subprocess.run(args,capture_output=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
                            typ,b=safe_image(pic.stdout)
                            cache.parent.mkdir(exist_ok=True)
                            tmp=cache.with_suffix('.'+secrets.token_hex(5))
                            tmp.write_bytes(b)
                            tmp.replace(cache)
                    self.send_response(200)
                    self.send_header('Content-Type',typ)
                    self.send_header('Content-Length',str(len(b)))
                    self.send_header('Cache-Control','no-store')
                    self.end_headers()
                    if not head:self.wfile.write(b)
                    return
                video=key.startswith('play/')
                if video:
                    path=Path(engine.library[key[5:]]['path'])
                    if path.suffix.lower() not in ('.mp4','.webm','.mov','.m4v','.mkv'):raise ValueError()
                elif key=='avatar':
                    name=engine.profile['avatar']
                    if name not in ('avatar.jpg','avatar.png','avatar.webp'):
                        raise ValueError()
                    path=engine.home/name
                elif key.startswith('captions/'):
                    path=Path(engine.library[key[9:]]['captions'])
                    if path.suffix!='.vtt':raise ValueError()
                elif re.fullmatch(r'[\w.-]+',key) and key not in ('.','..'):
                    path=ASSETS/key
                else:raise ValueError()
                with path.open('rb') as f:
                    length=os.fstat(f.fileno()).st_size
                    start=0;end=length-1
                    r=re.fullmatch(r'bytes=(\d*)-(\d*)',self.headers.get('Range','')) if video else None
                    if r:
                        if r[1]:
                            start=int(r[1])
                            if r[2]:end=min(end,int(r[2]))
                        elif r[2]:start=max(0,length-int(r[2]))
                        if not 0<=start<=end:
                            self.send_response(416);self.send_header('Content-Range','bytes */'+str(length));self.end_headers();return
                    self.send_response(206 if r else 200)
                    if r:self.send_header('Content-Range',f'bytes {start}-{end}/{length}')
                    typ=path.suffix.lower()
                    self.send_header('Content-Type',TYPES.get(typ) or mimetypes.guess_type(str(path))[0] or 'application/octet-stream')
                    self.send_header('Accept-Ranges','bytes')
                    self.send_header('Content-Length',str(end-start+1))
                    self.send_header('X-Content-Type-Options','nosniff')
                    self.send_header('Referrer-Policy','no-referrer')
                    self.send_header('Content-Security-Policy',"default-src 'self'; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'")
                    self.send_header('Cache-Control','no-store' if video else 'no-store' if key=='avatar' else 'private,max-age=600')
                    self.end_headers()
                    if head:return
                    f.seek(start)
                    left=end-start+1
                    while left:
                        buf=f.read(min(262144,left))
                        if not buf:break
                        self.wfile.write(buf)
                        left-=len(buf)
            except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):pass
            except (StreamError,MediaError):
                if not self.close_connection or not key.startswith('torrent/'):
                    try:self.send_error(503)
                    except OSError:pass
            except Exception:
                logging.debug('Local HTTP request failed',exc_info=True)
                self.send_error(404)
    ThreadingHTTPServer.request_queue_size=80
    srv=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    host='127.0.0.1:'+str(srv.server_port)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    return srv,'http://'+host+prefix

class Bridge:
    def __init__(self,engine):
        self._d=engine
        self._w=None
        self._tray=None
        self._timer=None
        self._explicit_exit=False
        self._compact_state=None
    def state(self,full):return self._d.snapshot(full)
    def media_ready(self):return media_tools_present()
    def _setup_media(self):
        try:
            ensure_media_tools()
            return True
        except Exception:
            logging.exception('Media tools setup')
            return False
    def discover(self,loaded=0):
        try:return self._d.cat.home_batch(loaded)
        except (OSError,ValueError):return {'error':'network'}
    def bio(self,description,nick=None):
        self._d.profile_bio(str(description),nick)
        return self.state(True)
    def avatar(self):
        choice=self._w.create_file_dialog(webview.FileDialog.OPEN,file_types=('Images (*.jpg;*.jpeg;*.png;*.webp)',))
        if not choice:
            return {}
        try:
            if self._d.profile_avatar(choice[0]):
                return {'state':self.state(True)}
        except OSError:
            logging.info('Avatar selection',exc_info=True)
        return {'error':'image'}
    def drop_avatar(self,encoded):
        if not isinstance(encoded,str) or len(encoded)>8*1024**2:
            return {'error':'image'}
        try:
            if self._d.save_avatar(base64.b64decode(encoded,validate=True)):
                return {'state':self.state(True)}
        except (ValueError,OSError):
            pass
        return {'error':'image'}
    def search(self,query,page):
        try:return self._d.cat.search(query,page)
        except Exception:
            logging.exception('Archive search');return {'error':'network'}
    def details(self,mid):
        return self._d.cat.enrich(mid)
    def options(self,mid):
        try:
            m=self._d.cat.resolve(mid)
            return dict(movie=public(m),items=[dict(size=v['size'],token=v['token'],label=v['label'],name=v['name'],
                width=v['w'],height=v['h'],edition=v.get('archive',''),duration=v.get('duration',m['duration']),
                provider=v.get('provider',m['source']),seeders=v.get('seeders'),release=v.get('release',''),hdr=v.get('hdr',False),
                dubbing=v.get('dubbing',''),hardSubs=v.get('hard_subs',False),
                ru=v.get('audio_ru',False) or m.get('audio_language')=='Russian',original=v.get('audio_original',True),
                subs=v.get('sub_ru',False) and v.get('audio_original',True)) for v in m['variants']])
        except LookupError:return {'error':'missing'}
        except Exception:
            logging.exception('Resolve');return {'error':'network'}
    def enqueue(self,mid,index,mode='original'):
        try:return self._d.start(mid,index,mode)
        except Exception:
            logging.exception('Queue');return 'read'
    def watch(self,mid,index,mode):
        try:
            if not self._setup_media():return {'status':'media_setup'}
            result=self._d.start(mid,index,mode,stream_only=True)
            return result if isinstance(result,dict) else {'status':result}
        except Exception:
            logging.exception('Online playback')
            return {'status':'network'}
    def viewed(self,mid):
        self._d.viewed(mid)
    def rate(self,mid,score):
        self._d.rate(mid,score)
        return self.state(True)
    def stop_preview(self,token):
        self._d.stop_preview(token)
    def action(self,mid,op):
        self._d.action(mid,op)
        return self.state(True)
    def remove_movie(self,mid,mode):
        if mode not in ('library','device'):return {'ok':False}
        ok=self._d.remove_movie(mid,mode=='library')
        return {'ok':ok,'state':self.state(True)}
    def config(self,key,value):return self._d.preferences(key,value)
    def folder(self):
        choice=self._w.create_file_dialog(webview.FileDialog.FOLDER,directory=self._d.conf['folder'])
        if choice and Path(choice[0]).is_dir():
            with self._d.lock:
                self._d.conf['folder']=choice[0]
                self._d.save()
        return self.state(True)
    def local(self):
        chosen=self._w.create_file_dialog(webview.FileDialog.OPEN,allow_multiple=True,file_types=('Video (*.mp4;*.webm;*.mov;*.m4v;*.mkv)',))
        if chosen:self._d.add_local(chosen)
        return self.state(True)
    def show_folder(self,mid):
        path=Path(self._d.library[mid]['path']).parent if mid else Path(self._d.conf['folder'])
        if not mid:path.mkdir(parents=True,exist_ok=True)
        if path.is_dir():os.startfile(str(path))
    def position(self,mid,seconds,duration,finished=False):
        self._d.position(mid,seconds,duration,finished)
    def reference(self,mid,license_only):
        number=self._d.cat.cache.get(mid,{}).get('wiki')
        if isinstance(number,int) and number>0:
            os.startfile('https://creativecommons.org/licenses/by-sa/4.0/' if license_only else 'https://ru.wikipedia.org/?curid='+str(number))
    def source(self,mid,token):
        m=self._d.cat.cache[mid]
        page=m.get('page','')
        v=next((x for x in m.get('variants',[]) if token==x['token']),None)
        if v and v.get('archive'):page=C+'details/'+v['archive']
        elif not page and m.get('imdb'):page='https://www.imdb.com/title/'+m['imdb']+'/'
        if re.fullmatch(r'https://(?:archive\.org/details/[a-zA-Z0-9._-]+|www\.imdb\.com/title/tt\d+/|video\.blender\.org/w/[a-f0-9-]+|studio\.blender\.org/projects/[a-z0-9-]+/)',page):
            os.startfile(page)
    def playback(self,enabled):
        self._surface(bool(enabled))
    def fullscreen(self,enabled):
        return self._surface(True,bool(enabled))
    def compact(self):
        self._surface(True,False,compact=True)
    def _surface(self,playing,fullscreen=None,compact=False):
        import System
        from System.Drawing import Color, Rectangle, Size
        from System.Windows.Forms import FormBorderStyle, FormWindowState, Screen
        from webview.platforms.winforms import DwmSetWindowAttribute
        result=False
        def apply_style():
            nonlocal result
            form=self._w.native
            screen=Screen.FromControl(form)
            if not compact and self._compact_state:
                bounds,minimum,border,topmost,show_icon,state=self._compact_state
                form.TopMost=topmost
                form.FormBorderStyle=border
                form.ShowIcon=show_icon
                form.MinimumSize=minimum
                form.Bounds=bounds
                form.WindowState=state
                self._compact_state=None
            if fullscreen is not None and form.is_fullscreen!=fullscreen:
                form.toggle_fullscreen()
            if compact and not self._compact_state:
                self._compact_state=(form.Bounds,form.MinimumSize,form.FormBorderStyle,
                                     form.TopMost,form.ShowIcon,form.WindowState)
                work=screen.WorkingArea
                scale=form.DeviceDpi/96
                width=min(round(480*scale),work.Width)
                height=min(round(300*scale),work.Height)
                margin=round(16*scale)
                form.WindowState=FormWindowState.Normal
                form.MinimumSize=Size(min(round(390*scale),width),min(round(200*scale),height))
                form.FormBorderStyle=FormBorderStyle.SizableToolWindow
                form.ShowIcon=False
                form.Bounds=Rectangle(max(work.X,work.Right-width-margin),max(work.Y,work.Bottom-height-margin),width,height)
                form.TopMost=True
            result=bool(form.is_fullscreen)
            form.BackColor=Color.Black if playing or self._d.conf['theme'] in ('dark','chalk') else Color.White
            form.browser.webview.DefaultBackgroundColor=form.BackColor
            hwnd=form.Handle.ToInt64()
            u=ctypes.windll.user32
            g=ctypes.windll.gdi32
            u.SetWindowRgn.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_int]
            g.CreateRectRgn.restype=ctypes.c_void_p
            g.DeleteObject.argtypes=[ctypes.c_void_p]
            full=form.is_fullscreen
            if fullscreen is not None and full:
                # A rectangular region also suppresses Win11 corner rounding when the theme changes.
                rc=g.CreateRectRgn(0,0,form.Width,form.Height)
                if rc and not u.SetWindowRgn(hwnd,rc,True):g.DeleteObject(rc)
            elif not full:
                u.SetWindowRgn(hwnd,None,True)
            DwmSetWindowAttribute(hwnd,33,1 if playing else 0)
            DwmSetWindowAttribute(hwnd,34,0xfffffffe if playing else 0xffffffff)
            DwmSetWindowAttribute(hwnd,35,0 if playing else 0xffffffff)
            DwmSetWindowAttribute(hwnd,36,0xffffff if playing else 0xffffffff)
        self._w.native.Invoke(System.Action(apply_style))
        return result
    def _ensure_tray(self):
        from System.Windows.Forms import ContextMenuStrip, NotifyIcon, ToolStripMenuItem
        if self._tray is None:
            self._tray=NotifyIcon()
            self._tray.Icon=self._w.native.Icon
            self._tray.Text='WWI'
            self._tray.DoubleClick+=lambda *_:self._w.native.Show()
        ru=self._d.conf['lang']=='ru'
        menu=ContextMenuStrip()
        show=ToolStripMenuItem('Открыть WWI' if ru else 'Open WWI')
        show.Click+=lambda *_:self._w.native.Show()
        menu.Items.Add(show)
        quit_item=ToolStripMenuItem('Выйти' if ru else 'Exit')
        quit_item.Click+=lambda *_:self._exit_tray()
        menu.Items.Add(quit_item)
        old=self._tray.ContextMenuStrip
        self._tray.ContextMenuStrip=menu
        if old is not None:old.Dispose()

    def _exit_tray(self):
        self._explicit_exit=True
        self._w.native.Close()

    def _close_window(self):
        if self._explicit_exit:
            return True
        if self._compact_state:
            threading.Thread(target=lambda:self._w.run_js('restorePip()'),daemon=True).start()
            return False
        if not self._d.conf['background']:
            return True
        if not self._d.has_active():
            return True
        self._ensure_tray()
        self._tray.Visible=True
        self._w.native.Hide()
        threading.Thread(target=lambda:self._w.run_js('if (current) closePlayer()'),daemon=True).start()
        return False

    def _notify(self,title):
        import System
        from System.Windows.Forms import ToolTipIcon
        def announce():
            self._ensure_tray()
            self._tray.Visible=True
            heading='Загрузка завершена' if self._d.conf['lang']=='ru' else 'Download complete'
            self._tray.ShowBalloonTip(5000,'WWI  ·  '+heading,title,ToolTipIcon.Info)
        self._w.native.Invoke(System.Action(announce))
        if self._timer:self._timer.cancel()
        def hide():
            if self._d.quitting:return
            def hide_visible():
                if self._tray and self._w.native.Visible:self._tray.Visible=False
            try:self._w.native.BeginInvoke(System.Action(hide_visible))
            except Exception:pass
        self._timer=threading.Timer(12,hide)
        self._timer.daemon=True
        self._timer.start()


def run(home,on_ready=None,hidden=False):
    home.mkdir(exist_ok=True,parents=True)
    logging.basicConfig(filename=str(home/'wwi.log'),level=logging.WARNING,encoding='utf-8')
    engine=Engine(home)
    api=Bridge(engine)
    srv,url=serve(engine)
    engine.notify=api._notify
    webview.settings['ALLOW_FILE_URLS']=False
    webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER']=False
    import ctypes.wintypes
    work=ctypes.wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(48,0,ctypes.byref(work),0)
    width=min(1310,max(840,work.right-work.left-32))
    height=min(865,max(580,work.bottom-work.top-32))
    w=webview.create_window('WWI',url,js_api=api,width=width,height=height,min_size=(840,580),
          background_color='#ffffff',shadow=False,hidden=hidden,focus=not bool(on_ready),**({'x':-2600,'y':20} if on_ready else {}))
    api._w=w
    def ready():
        import System
        def configure():
            ctypes.windll.user32.SetPropW(ctypes.c_void_p(w.native.Handle.ToInt64()),'WWI_Window_174',ctypes.c_void_p(1))
            native=w.native.browser.webview
            native.AllowExternalDrop=True
            core=native.CoreWebView2
            core.Settings.IsZoomControlEnabled=False
            def nav(sender,args):
                if not str(args.Uri).startswith(url):args.Cancel=True
            core.NavigationStarting+=nav
            api._nav=nav
        try:w.native.Invoke(System.Action(configure))
        except Exception:logging.exception('WebView preferences')
        if on_ready:on_ready(w,engine,api)
        elif not media_tools_present():threading.Thread(target=api._setup_media,daemon=True).start()
    def closing():
        if api._tray:api._tray.Dispose()
    w.events.loaded+=ready
    w.events.closing+=api._close_window
    w.events.closed+=closing
    try:
        webview.start(gui='edgechromium',icon=str(ASSETS/'wwi.ico'),private_mode=False,storage_path=str(home/'WebView'))
    finally:
        engine.shutdown()
        srv.shutdown()
        srv.server_close()

if __name__=='__main__':
    if '--self-test' in sys.argv:
        from check import check
        sys.exit(check(run))
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.restype=ctypes.c_void_p
    mutex=kernel.CreateMutexW(None,False,'Local\\WWC_Desktop_0a575dce')
    if ctypes.get_last_error()==183:
        user=ctypes.windll.user32
        hwnd=user.FindWindowW(None,'WWI') or user.FindWindowW(None,'WWC')
        if hwnd:
            user.ShowWindow(hwnd,9 if user.IsIconic(hwnd) else 5)
            user.SetForegroundWindow(hwnd)
            if not user.GetPropW(hwnd,'WWI_Window_174'):
                ctypes.windll.user32.MessageBoxW(None,'Закройте предыдущую версию приложения и запустите WWI.','WWI',64)
        sys.exit(0)
    base=Path(os.environ['LOCALAPPDATA'])
    home=base/'WWI'
    legacy=base/'WWC'
    if not (home/'state.json').is_file() and (legacy/'state.json').is_file():home=legacy
    try:run(home)
    except Exception as e:
        logging.exception('Startup')
        ctypes.windll.user32.MessageBoxW(None,'Не удалось запустить WWI. Проверьте установку Microsoft Edge WebView2.\n\n'+str(e),'WWI',16)

