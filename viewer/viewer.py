#!/usr/bin/env python3
"""Browse and play the recordings in a web browser at home.

It only reads the recordings folder. Standard library only. Set TZ to see
your local time.

    VIEWER_PASSWORD_FILE=password.txt viewer.py --recordings /mnt/recordings
"""
import argparse
import base64
import calendar
import hmac
import html
import os
import re
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TYPES = {'.mp4': 'video/mp4', '.jpg': 'image/jpeg', '.mjpeg': 'video/x-motion-jpeg'}
FOLDERS = {'clips': 'People', 'full': 'Full video'}
DESIGN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'design')
FONTS = ('archivo-black.woff2', 'space-grotesk-400.woff2', 'space-grotesk-500.woff2',
         'space-grotesk-700.woff2')
# The recorder names files by their UTC time: clips to the second, full video
# to the start of its ten minutes.
NAME = re.compile(r'(\d{8}-(?:\d{6}|\d{4}))(?:-(\d+))?\.(mp4|mjpeg)$')
# An .mjpeg untouched for this long should have been converted by now.
STALE_SECONDS = 30 * 60


def parse_utc(stamp):
    """Seconds since 1970 for YYYYmmdd-HHMM[SS] in UTC, or None."""
    try:
        form = '%Y%m%d-%H%M%S' if len(stamp) == 15 else '%Y%m%d-%H%M'
        return calendar.timegm(time.strptime(stamp, form))
    except ValueError:
        return None


def scan(root, folder):
    """The recordings in one folder, newest first.

    A recording is ready when its .mp4 exists and no same-named .mjpeg does.
    """
    try:
        names = os.listdir(os.path.join(root, folder))
    except FileNotFoundError:
        return []
    stems = {}
    for name in names:
        m = NAME.match(name)
        if m:
            stem = m.group(1) + ('-' + m.group(2) if m.group(2) else '')
            stems.setdefault((stem, m.group(1), int(m.group(2) or 1)), set()).add(m.group(3))
    found = []
    for (stem, stamp, part), kinds in stems.items():
        start = parse_utc(stamp)
        ext = 'mjpeg' if 'mjpeg' in kinds else 'mp4'
        rel = '%s/%s.%s' % (folder, stem, ext)
        path = os.path.join(root, folder, '%s.%s' % (stem, ext))
        if start is None or not inside(root, path):
            continue
        try:
            st = os.stat(path)
        except OSError:  # converted or deleted by the recorder meanwhile
            continue
        state = 'ready'
        if ext == 'mjpeg':
            state = 'pending' if time.time() - st.st_mtime < STALE_SECONDS else 'unavailable'
        thumb = '%s/%s.jpg' % (folder, stem)
        found.append({
            'rel': rel, 'start': start, 'part': part, 'size': st.st_size, 'state': state,
            'thumb': thumb if resolve(root, thumb) else None,
        })
    found.sort(key=lambda r: (r['start'], r['part']), reverse=True)
    return found


def inside(root, path):
    root = os.path.realpath(root)
    return os.path.realpath(path).startswith(os.path.join(root, ''))


def resolve(root, rel):
    """The file a request names, or None if it must not be served."""
    parts = rel.split('/')
    if len(parts) != 2 or parts[0] not in FOLDERS or '\0' in rel or parts[1].startswith('.'):
        return None
    if os.path.splitext(parts[1])[1] not in TYPES:
        return None
    path = os.path.join(root, *parts)
    if not inside(root, path) or not os.path.isfile(path):
        return None
    return path


def byte_range(header, size):
    """(start, end) for a Range header, None to send all, False if unsatisfiable."""
    m = re.match(r'bytes=(\d*)-(\d*)$', header or '')
    if not m or m.group(1) == m.group(2) == '':
        return None
    first, last = m.groups()
    if first == '':
        start, end = max(size - int(last), 0), size - 1
    else:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    if start > end or start >= size:
        return False
    return start, end


def human(n):
    for unit in ('B', 'KB', 'MB'):
        if n < 1000:
            return '%.0f %s' % (n, unit)
        n /= 1000.0
    return '%.1f GB' % n


def stylesheet():
    """The design system in design/, put into the page so it needs no more requests."""
    parts = []
    for name in ('tokens.css', 'components.css'):
        with open(os.path.join(DESIGN, name), encoding='utf-8') as f:
            parts.append(f.read())
    return ''.join(parts)


PAGE = """<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Recordings</title>
<style>
STYLE</style>
<h1 class="title">Recordings</h1>
BODY
<script>
var player = document.getElementById('player');
document.addEventListener('click', function (e) {
  var a = e.target.closest('a[data-play]');
  if (!a) return;
  e.preventDefault();
  var el = document.createElement('video');
  el.src = a.href;
  el.controls = el.autoplay = el.playsInline = true;
  player.replaceChildren(el);
  document.querySelectorAll('.card.is-playing').forEach(function (c) { c.classList.remove('is-playing'); });
  a.closest('.card').classList.add('is-playing');
});
</script>
</html>
""".replace('STYLE', stylesheet())


def url_of(rel):
    return '/file/' + urllib.parse.quote(rel)


def nav(kind, links):
    return '<nav class="%s">%s</nav>' % (kind, ''.join(
        '<a href="%s"%s%s>%s</a>' % (html.escape(href), ' class="%s"' % style if style else '',
                                     ' aria-current="page"' if on else '', text)
        for href, text, on, style in links))


def weekday(day):
    """The class that gives a YYYY-mm-dd day its colour."""
    names = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
    return 'day-' + names[time.strptime(day, '%Y-%m-%d').tm_wday]


def card(r):
    if r['thumb']:
        picture = '<img class="card-picture" src="%s" alt="" loading="lazy">' % url_of(r['thumb'])
    else:
        picture = '<span class="card-picture" aria-hidden="true">%s</span>' % (
            '&#9654;' if r['state'] == 'ready' else '')
    time_ = '<span class="card-time">%s</span>' % r['time']
    if r['state'] == 'ready':
        body = '%s<span class="card-meta">%s</span>' % (time_, human(r['size']))
        return '<li class="card"><a class="card-play" href="%s" data-play>%s' \
               '<span class="card-body">%s</span></a></li>' % (url_of(r['rel']), picture, body)
    if r['state'] == 'pending':
        body = time_ + '<span class="badge badge-pending">Not ready yet</span>'
    else:
        body = time_ + '<span class="badge badge-unavailable">Cannot play here</span>' \
                       '<a class="card-meta" href="%s" download>Download %s</a>' % (
                           url_of(r['rel']), human(r['size']))
    return '<li class="card">%s<div class="card-body">%s</div></li>' % (picture, body)


def page(root, folder, day):
    """One day of one folder. Days and times are the server's local ones."""
    if folder not in FOLDERS:
        folder = 'clips'
    recordings = scan(root, folder)
    for r in recordings:
        local = time.localtime(r['start'])
        r['day'] = time.strftime('%Y-%m-%d', local)
        r['time'] = time.strftime('%H:%M:%S' if folder == 'clips' else '%H:%M', local)
        if r['part'] > 1:  # the recorder restarted within these ten minutes
            r['time'] += ' (part %d)' % r['part']
    out = [nav('tabs', (('/?show=' + f, text, f == folder, '') for f, text in FOLDERS.items()))]
    days = sorted({r['day'] for r in recordings}, reverse=True)
    if not days:
        out.append('<p class="empty">No recordings yet.</p>')
        return PAGE.replace('BODY', ''.join(out))
    if day not in days:
        day = days[0]
    out.append(nav('chips', (('/?show=%s&day=%s' % (folder, d), d, d == day, weekday(d))
                              for d in days)))
    shown = [r for r in recordings if r['day'] == day]
    zone = time.strftime('%Z', time.localtime(shown[0]['start']))
    out.append('<div class="player" id="player"></div><ul class="cards %s">' % weekday(day))
    out.extend(card(r) for r in shown)
    out.append('</ul><p class="footnote">Times are %s.</p>' % html.escape(zone))
    return PAGE.replace('BODY', ''.join(out))


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = 60
    root = password = None

    def authorised(self):
        kind, _, value = self.headers.get('Authorization', '').partition(' ')
        if kind.lower() != 'basic':
            return False
        try:
            given = base64.b64decode(value).split(b':', 1)[1]
        except (ValueError, IndexError):
            return False
        return hmac.compare_digest(given, self.password.encode())

    def reply(self, status, body=b'', headers=()):
        self.send_response(status)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_GET(self):
        if not self.authorised():
            time.sleep(1)  # slows password guessing
            return self.reply(401, b'Password needed\n',
                              [('WWW-Authenticate', 'Basic realm="Recordings"')])
        url = urllib.parse.urlsplit(self.path)
        if url.path == '/':
            query = urllib.parse.parse_qs(url.query)
            body = page(self.root, query.get('show', [''])[0],
                        query.get('day', [''])[0]).encode('utf-8')
            return self.reply(200, body, [('Content-Type', 'text/html; charset=utf-8'),
                                          ('Cache-Control', 'no-store')])
        if url.path.startswith('/font/') and url.path[6:] in FONTS:
            with open(os.path.join(DESIGN, 'fonts', url.path[6:]), 'rb') as f:
                return self.reply(200, f.read(), [('Content-Type', 'font/woff2'),
                                                  ('Cache-Control', 'private, max-age=604800')])
        if url.path.startswith('/file/'):
            rel = urllib.parse.unquote(url.path[6:])
            path = resolve(self.root, rel)
            if path:
                return self.send_recording(path)
        self.reply(404, b'Not found\n')

    do_HEAD = do_GET

    def send_recording(self, path):
        try:
            f = open(path, 'rb')
        except OSError:
            return self.reply(404, b'Not found\n')
        with f:
            size = os.fstat(f.fileno()).st_size
            wanted = byte_range(self.headers.get('Range'), size)
            if wanted is False:
                return self.reply(416, headers=[('Content-Range', 'bytes */%d' % size)])
            start, end = wanted or (0, size - 1)
            self.send_response(206 if wanted else 200)
            self.send_header('Content-Type', TYPES[os.path.splitext(path)[1]])
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Cache-Control', 'private, no-cache')
            if wanted:
                self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
            left = end - start + 1
            self.send_header('Content-Length', str(left))
            self.end_headers()
            if self.command == 'HEAD':
                return
            f.seek(start)
            while left:
                chunk = f.read(min(left, 65536))
                if not chunk:  # file shrank: the length promised cannot be met
                    self.close_connection = True
                    break
                self.wfile.write(chunk)
                left -= len(chunk)


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Browsers drop connections while seeking; that is not worth a traceback.
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def read_password():
    path = os.environ.get('VIEWER_PASSWORD_FILE')
    if path:
        with open(path) as f:
            return f.readline().rstrip('\r\n')
    return os.environ.get('VIEWER_PASSWORD', '')


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--recordings', default=os.environ.get('RECORDINGS', '/mnt/recordings'))
    p.add_argument('--host', default=os.environ.get('HOST', '0.0.0.0'))
    p.add_argument('--port', type=int, default=int(os.environ.get('PORT', '8000')))
    a = p.parse_args()
    password = read_password()
    if len(password) < 8:
        sys.exit('Set VIEWER_PASSWORD_FILE or VIEWER_PASSWORD (8 characters or more).')
    if not os.path.isdir(a.recordings):
        sys.exit('No recordings folder at %s' % a.recordings)
    Handler.root, Handler.password = a.recordings, password
    print('Serving %s on port %d' % (a.recordings, a.port), flush=True)
    Server((a.host, a.port), Handler).serve_forever()


if __name__ == '__main__':
    main()
