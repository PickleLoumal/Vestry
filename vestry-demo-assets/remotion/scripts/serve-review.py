"""Local-only review server with byte ranges for frame seeking in MP4s."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse, re
ROOT = Path(__file__).resolve().parents[1] / 'research'
class ReviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)
    def send_head(self):
        self.remaining = None
        path = Path(self.translate_path(self.path))
        if not path.is_file():
            return super().send_head()
        size = path.stat().st_size
        header = self.headers.get('Range')
        start, end = 0, size - 1
        if header:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', header)
            if not match or not any(match.groups()):
                self.send_error(416); return None
            a, b = match.groups()
            if a:
                start = int(a); end = min(int(b), end) if b else end
            else:
                start = max(0, size-int(b))
            if start > end or start >= size:
                self.send_error(416); return None
        stream = path.open('rb'); stream.seek(start)
        self.send_response(206 if header else 200)
        self.send_header('Content-Type', self.guess_type(str(path)))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end-start+1))
        self.send_header('Cache-Control', 'no-cache')
        if header: self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers(); self.remaining = end-start+1
        return stream
    def copyfile(self, source, outputfile):
        if self.remaining is None: return super().copyfile(source, outputfile)
        try:
            while self.remaining > 0:
                chunk = source.read(min(1024*1024,self.remaining))
                if not chunk: break
                outputfile.write(chunk); self.remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError): pass
if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--port',type=int,default=8768)
    port=p.parse_args().port
    print(f'http://127.0.0.1:{port}/review.html', flush=True)
    ThreadingHTTPServer(('127.0.0.1',port),ReviewHandler).serve_forever()
