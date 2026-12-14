"""Download and cache the official IMDb title.ratings feed."""
import concurrent.futures
import gzip
import logging
import threading
import time

import requests

URL = 'https://datasets.imdbws.com/title.ratings.tsv.gz'
MAX_DOWNLOAD = 32 * 1024**2
PAGE_SIZE = 16384
MAX_IMDB_NUMBER = 100_000_000


def load_ratings(path):
    pages = {}
    with gzip.open(path,'rb') as file:
        if file.readline().strip()!=b'tconst\taverageRating\tnumVotes':
            raise ValueError('IMDb ratings header')
        for line in file:
            ident,rating,_ = line.split(b'\t',2)
            number = int(ident[2:])
            score = round(float(rating)*10)
            if not ident.startswith(b'tt') or not 1<=number<=MAX_IMDB_NUMBER or not 10<=score<=100:
                raise ValueError('IMDb ratings row')
            page,offset = divmod(number,PAGE_SIZE)
            if page not in pages:
                pages[page] = bytearray(PAGE_SIZE)
            pages[page][offset] = score
    if not pages:
        raise ValueError('IMDb ratings are empty')
    return pages


class IMDbRatings:
    def __init__(self, path):
        self.path=path
        self.pool=concurrent.futures.ThreadPoolExecutor(1,thread_name_prefix='imdb')
        self.lock=threading.Lock()
        self.pending=None
        self.started=0

    def _load(self):
        try:
            if time.time()-self.path.stat().st_mtime<86400:
                return load_ratings(self.path)
        except (OSError,ValueError,EOFError):
            pass
        temp=self.path.with_suffix('.tmp')
        try:
            with requests.get(URL,timeout=(4,9),allow_redirects=False,stream=True) as response:
                if response.status_code!=200:
                    raise OSError('IMDb ratings unavailable')
                total=0
                deadline=time.monotonic()+35
                with temp.open('wb') as file:
                    for part in response.iter_content(65536):
                        total+=len(part)
                        if total>MAX_DOWNLOAD or time.monotonic()>deadline:
                            raise ValueError('IMDb ratings transfer limit')
                        file.write(part)
            values=load_ratings(temp)
            temp.replace(self.path)
            return values
        except (OSError,ValueError,EOFError,requests.RequestException):
            logging.info('Could not refresh IMDb ratings',exc_info=True)
            return load_ratings(self.path) if self.path.is_file() else {}
        finally:
            temp.unlink(missing_ok=True)

    def lookup(self, imdb):
        number=int(imdb[2:])
        page,offset=divmod(number,PAGE_SIZE)
        with self.lock:
            now=time.monotonic()
            if self.pending is None or self.pending.done() and now-self.started>3600:
                self.pending=self.pool.submit(self._load)
                self.started=now
            future=self.pending
        values=future.result(timeout=42).get(page)
        score=values[offset] if values else 0
        return score/10 if score else None
