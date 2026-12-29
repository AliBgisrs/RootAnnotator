r"""RootAnnotator: a small local tool for drawing root masks by hand.

It needs only Python 3 (standard library). It serves one page to the browser on this computer (127.0.0.1) and
writes the masks into the folders next to it:

    images\photo1.jpg          ->  masks\photo1.png
    crops\C01.png              ->  masks_crops\C01.png
    whole_photographs\W01.jpg  ->  masks_whole\W01.png

A mask is an 8-bit single-channel PNG of the same size as the picture: 0 = background, 255 = root.
The page saves by itself every 30 seconds; the time spent on each picture is measured and written to time_log.csv.
"""
import argparse
import csv
import json
import os
import shutil
import struct
import sys
import threading
import time
import webbrowser
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = '1.0'
HERE = Path(__file__).resolve().parent
SOURCES = (('images', 'masks', 'image'), ('crops', 'masks_crops', 'crop'),
           ('whole_photographs', 'masks_whole', 'whole'))
EXTS = ('.png', '.jpg', '.jpeg')
MAX_PIXELS = 40_000_000
KEEP_BACKUPS = 5
LOCK = threading.Lock()
TO_255 = bytes([0] + [255] * 255)


def image_size(path):
    """Width and height from the file header (PNG or JPEG), without any image library."""
    with open(path, 'rb') as f:
        head = f.read(26)
        if head[:8] == b'\x89PNG\r\n\x1a\n':
            return struct.unpack('>II', head[16:24])
        if head[:2] != b'\xff\xd8':
            raise ValueError('not a PNG or JPEG file')
        f.seek(2)
        while True:
            b = f.read(1)
            if not b:
                raise ValueError('no size found in the JPEG file')
            if b != b'\xff':
                continue
            marker = f.read(1)
            while marker == b'\xff':
                marker = f.read(1)
            m = marker[0]
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                continue
            seg = struct.unpack('>H', f.read(2))[0]
            if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack('>xHH', f.read(5))
                return w, h
            f.seek(seg - 2, 1)


def upright_jpeg(data):
    """Return the JPEG bytes with the EXIF orientation set to 1, so that every browser shows the stored pixel
    grid unrotated (the masks must line up with the pixels that the analysis programs read)."""
    if data[:2] != b'\xff\xd8':
        return data, False
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        if marker in (0xDA, 0xD9):
            break
        seg = struct.unpack('>H', data[pos + 2:pos + 4])[0]
        if marker == 0xE1 and data[pos + 4:pos + 10] == b'Exif\x00\x00':
            t = pos + 10
            end = pos + 2 + seg
            order = {b'II': '<', b'MM': '>'}.get(data[t:t + 2])
            if order is None:
                return data, False
            ifd = t + struct.unpack(order + 'I', data[t + 4:t + 8])[0]
            if ifd + 2 > end:
                return data, False
            for k in range(struct.unpack(order + 'H', data[ifd:ifd + 2])[0]):
                e = ifd + 2 + 12 * k
                if e + 12 > end:
                    break
                if struct.unpack(order + 'H', data[e:e + 2])[0] == 0x0112:
                    if struct.unpack(order + 'H', data[e + 8:e + 10])[0] in (0, 1):
                        return data, False
                    return data[:e + 8] + struct.pack(order + 'H', 1) + data[e + 10:], True
            return data, False
        pos += 2 + seg
    return data, False


def write_gray_png(path, width, height, pixels):
    """pixels: bytes of length width*height holding 0 or 255. Written to a temporary file, then swapped in."""
    rows = bytearray(height * (width + 1))
    view = memoryview(pixels)
    for y in range(height):
        start = y * (width + 1) + 1
        rows[start:start + width] = view[y * width:(y + 1) * width]

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(bytes(rows), 6)) + chunk(b'IEND', b''))
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(png)
    os.replace(tmp, path)


class Store:
    def __init__(self, data_dir):
        self.dir = Path(data_dir)
        self.items = {}
        self.order = []
        self.backed_up = set()
        for src, dst, kind in SOURCES:
            folder = self.dir / src
            if not folder.is_dir():
                continue
            for p in sorted(folder.iterdir()):
                if p.suffix.lower() not in EXTS or p.stem in self.items:
                    continue
                try:
                    w, h = image_size(p)
                except Exception as e:
                    print(f'  skipped {p.name}: {e}')
                    continue
                if w * h > MAX_PIXELS:
                    print(f'  skipped {p.name}: too large ({w} x {h})')
                    continue
                (self.dir / dst).mkdir(exist_ok=True)
                self.items[p.stem] = {'name': p.stem, 'kind': kind, 'width': int(w), 'height': int(h),
                                      'image': p, 'mask': self.dir / dst / f'{p.stem}.png'}
                self.order.append(p.stem)
        order_file = self.dir / 'order.txt'
        if order_file.is_file():
            wanted = [s.strip() for s in order_file.read_text(encoding='utf-8').split() if s.strip()]
            first = [n for n in wanted if n in self.items]
            self.order = first + [n for n in self.order if n not in first]
        self.progress_file = self.dir / 'progress.json'
        self.progress = {'annotator': '', 'items': {}}
        if self.progress_file.is_file():
            try:
                self.progress = json.loads(self.progress_file.read_text(encoding='utf-8'))
                self.progress.setdefault('annotator', '')
                self.progress.setdefault('items', {})
            except Exception:
                shutil.copy2(self.progress_file, self.dir / f'progress_unreadable_{int(time.time())}.json')
                print('  progress.json could not be read; a copy was kept and a new one is started.')

    def listing(self):
        out = []
        for n in self.order:
            it = self.items[n]
            st = self.progress['items'].get(n, {})
            out.append({'name': n, 'kind': it['kind'], 'width': it['width'], 'height': it['height'],
                        'has_mask': it['mask'].is_file(), 'status': st.get('status', 'new'),
                        'seconds': st.get('seconds', 0), 'notes': st.get('notes', '')})
        return {'version': VERSION, 'annotator': self.progress.get('annotator', ''), 'items': out}

    def save_progress(self):
        tmp = self.progress_file.with_name('progress.json.tmp')
        tmp.write_text(json.dumps(self.progress, indent=1), encoding='utf-8')
        os.replace(tmp, self.progress_file)
        try:                                           # the log may be open in a spreadsheet: then skip it this time
            with open(self.dir / 'time_log.csv', 'w', newline='', encoding='utf-8') as f:
                w = csv.writer(f)
                w.writerow(['code', 'date', 'minutes', 'annotator_initials', 'notes', 'status'])
                for n in self.order:
                    st = self.progress['items'].get(n, {})
                    w.writerow([n, st.get('updated', ''), round(st.get('seconds', 0) / 60, 1) if st else '',
                                self.progress.get('annotator', '') if st else '', st.get('notes', ''),
                                st.get('status', '')])
        except OSError:
            pass

    def update_state(self, body):
        with LOCK:
            if 'annotator' in body:
                self.progress['annotator'] = str(body['annotator'])[:20]
            n = body.get('name')
            if n in self.items:
                st = self.progress['items'].setdefault(n, {'seconds': 0, 'status': 'new', 'notes': ''})
                if 'seconds' in body:
                    st['seconds'] = max(float(st.get('seconds', 0)), float(body['seconds']))
                if body.get('status') in ('new', 'started', 'done'):
                    st['status'] = body['status']
                if 'notes' in body:
                    st['notes'] = str(body['notes'])[:2000]
                st['updated'] = time.strftime('%Y-%m-%d')
            self.save_progress()

    def save_mask(self, name, data):
        it = self.items[name]
        if len(data) != it['width'] * it['height']:
            raise ValueError(f'expected {it["width"] * it["height"]} bytes, received {len(data)}')
        with LOCK:
            if it['mask'].is_file() and name not in self.backed_up:
                bdir = self.dir / 'backups'
                bdir.mkdir(exist_ok=True)
                shutil.copy2(it['mask'], bdir / f'{name}_{time.strftime("%Y%m%d-%H%M%S")}.png')
                for old in sorted(bdir.glob(f'{name}_*.png'))[:-KEEP_BACKUPS]:
                    old.unlink()
            self.backed_up.add(name)
            write_gray_png(it['mask'], it['width'], it['height'], data.translate(TO_255))


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], ConnectionError):
            return                                     # a closed browser page is not an error worth printing
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    store = None
    server_version = 'RootAnnotator/' + VERSION

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype='application/json'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode('utf-8')
        try:
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:                        # the page was closed or reloaded while we answered
            self.close_connection = True

    def _local(self):
        """Refuse requests that another web site makes the browser send to this tool."""
        host = self.headers.get('Host', '')
        port = self.server.server_address[1]
        if host not in (f'127.0.0.1:{port}', f'localhost:{port}'):
            return False
        origin = self.headers.get('Origin')
        return origin is None or origin in (f'http://127.0.0.1:{port}', f'http://localhost:{port}')

    def _item(self, query):
        name = (query.get('name') or [''])[0]
        return self.store.items.get(name)

    def do_GET(self):
        if not self._local():
            return self._send(403, {'error': 'not allowed'})
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            if url.path in ('/', '/index.html'):
                return self._send(200, (HERE / 'index.html').read_bytes(), 'text/html; charset=utf-8')
            if url.path == '/api/list':
                return self._send(200, self.store.listing())
            if url.path in ('/api/image', '/api/maskpng'):
                it = self._item(q)
                if it is None:
                    return self._send(404, {'error': 'unknown picture'})
                p = it['image'] if url.path == '/api/image' else it['mask']
                if not p.is_file():
                    return self._send(404, {'error': 'no file'})
                data = p.read_bytes()
                if p.suffix.lower() == '.png':
                    return self._send(200, data, 'image/png')
                return self._send(200, upright_jpeg(data)[0], 'image/jpeg')
            return self._send(404, {'error': 'not found'})
        except Exception as e:
            return self._send(500, {'error': str(e)})

    def do_POST(self):
        if not self._local():
            return self._send(403, {'error': 'not allowed'})
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            n = int(self.headers.get('Content-Length', '0'))
            if n < 0 or n > MAX_PIXELS:
                return self._send(413, {'error': 'too large'})
            data = self.rfile.read(n)
            if url.path == '/api/mask':
                it = self._item(q)
                if it is None:
                    return self._send(404, {'error': 'unknown picture'})
                self.store.save_mask(it['name'], data)
                return self._send(200, {'ok': True, 'saved': time.strftime('%H:%M:%S')})
            if url.path == '/api/state':
                self.store.update_state(json.loads(data.decode('utf-8')))
                return self._send(200, {'ok': True})
            return self._send(404, {'error': 'not found'})
        except Exception as e:
            return self._send(500, {'error': str(e)})


def main():
    ap = argparse.ArgumentParser(description='RootAnnotator: draw root masks by hand.')
    ap.add_argument('--data', default=str(HERE.parent), help='folder that holds the images\\ folder')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true')
    args = ap.parse_args()

    store = Store(args.data)
    if not store.items:
        print(f'No pictures were found. Put PNG or JPEG pictures into this folder and start again:')
        print(f'   {store.dir}\\images')
        kit = HERE.parent.parent
        if (kit / 'for_student').is_dir():
            print()
            print('This folder holds only the program. To draw, open one of these folders and')
            print('double-click "Start annotation.bat" there:')
            for name in ('for_student', 'for_second_annotator'):
                if (kit / name).is_dir():
                    print(f'   {kit / name}')
            if (kit / '_app_test').is_dir():
                print('To try the program on three test pictures, double-click "Try the app.bat" in')
                print(f'   {kit}')
        return 1
    Handler.store = store
    server = None
    for port in range(args.port, args.port + 20):
        try:
            server = QuietServer(('127.0.0.1', port), Handler)
            break
        except OSError:
            continue
    if server is None:
        print('No free port was found.')
        return 1
    url = f'http://127.0.0.1:{server.server_address[1]}/'
    print(f'RootAnnotator {VERSION}: {len(store.items)} pictures in {store.dir}')
    print(f'Open {url} in Chrome, Edge or Firefox (it opens by itself).')
    print('Keep this window open while you work. Close it when you have finished.')
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
