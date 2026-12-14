"""Install the exact, upstream Windows media tools for WWI."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import threading
from zipfile import ZipFile

import requests

BIN = (Path(os.environ['LOCALAPPDATA'])/'WWI'/'media_tools' if getattr(sys,'frozen',False)
       else Path(__file__).resolve().parent/'media_tools')
TOOLS = (
    ('ffmpeg.exe', 'https://files.pythonhosted.org/packages/d9/07/73b19acba7237928a8199c5526d9370b842bf51db457c4cbe835d7d2b9cd/imageio_ffmpeg-0.8.2-py3-none-win_amd64.whl',
     'imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe', '3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec'),
    ('ffprobe.exe', 'https://registry.npmjs.org/@ffprobe-installer/win32-x64/-/win32-x64-5.1.0.tgz',
     'package/ffprobe.exe', 'f28c4751e7367205267025aaf0fcfc921e34d9b7edaa46bd9c8abaf367fc9051'),
)
_lock=threading.Lock()
_ready=False


def matches(path,expected):
    if not path.is_file():
        return False
    checksum=sha256()
    with path.open('rb') as exe:
        while chunk:=exe.read(1024**2):
            checksum.update(chunk)
    return checksum.hexdigest()==expected


def fetch_tool(path,url,member,expected):
    with tempfile.TemporaryFile() as archive, requests.get(url,timeout=(8,35),stream=True,allow_redirects=False) as response:
        response.raise_for_status()
        if response.status_code!=200:
            raise OSError('Media tool archive unavailable')
        for chunk in response.iter_content(chunk_size=256*1024):
            archive.write(chunk)
            if archive.tell()>64*1024**2:
                raise OSError('Unexpected media tool archive size')
        archive.seek(0)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            candidate=Path(temp)/path.name
            with candidate.open('wb') as output:
                if url.endswith('.whl'):
                    with ZipFile(archive) as package, package.open(member) as exe:
                        if package.getinfo(member).file_size>128*1024**2:
                            raise OSError('Unexpected media tool size')
                        shutil.copyfileobj(exe,output)
                else:
                    with tarfile.open(fileobj=archive,mode='r:gz') as package:
                        entry=package.getmember(member)
                        if not entry.isfile() or entry.size>128*1024**2:
                            raise OSError('Unexpected media tool entry')
                        with package.extractfile(entry) as exe:
                            shutil.copyfileobj(exe,output)
            if not matches(candidate,expected):
                raise OSError(f'Unexpected checksum for {path.name}')
            candidate.replace(path)


def ensure_media_tools():
    global _ready
    with _lock:
        if _ready:
            return
        BIN.mkdir(exist_ok=True,parents=True)
        for name,url,member,expected in TOOLS:
            path=BIN/name
            if not matches(path,expected):
                fetch_tool(path,url,member,expected)
        _ready=True


def media_tools_present():
    return all((BIN/name).is_file() for name, *_ in TOOLS)


if __name__=='__main__':
    ensure_media_tools()
    print('FFmpeg and ffprobe ready')
