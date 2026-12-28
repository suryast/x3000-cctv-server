#!/usr/bin/env python3
"""Record the camera's live view and report every interruption.

record.py http://CAMERA:8080 --out DIR [--login FILE] [--seconds 3600] [--keep-free-gb 10]
"""
import argparse
import base64
import http.client
import os
import shutil
import time
import urllib.error
import urllib.request

p = argparse.ArgumentParser()
p.add_argument('camera', help='address of the camera app, e.g. http://CAMERA_ADDRESS:8080')
p.add_argument('--out', default='recordings')
p.add_argument('--login', help='file with one line, name:password, if the camera asks for it')
p.add_argument('--seconds', type=int, default=3600)
p.add_argument('--keep-free-gb', type=float, default=10,
               help='stop before the disk has less than this free')
a = p.parse_args()

os.makedirs(a.out, exist_ok=True)
log = open(os.path.join(a.out, 'record.log'), 'a', buffering=1)


def note(line):
    line = '%s %s' % (time.strftime('%F %T'), line)
    print(line, flush=True)
    log.write(line + '\n')


def camera_request(url):
    """The request for the video, with the login from --login if there is one."""
    request = urllib.request.Request(url)
    if a.login:
        # Read each time, so that a corrected file works without a restart.
        with open(a.login, encoding='utf-8') as f:
            line = f.readline().rstrip('\r\n')
        if ':' not in line:
            raise ValueError('%s needs one line, name:password' % a.login)
        # Unredirected: the password is never passed on to another address.
        request.add_unredirected_header(
            'Authorization', 'Basic ' + base64.b64encode(line.encode('utf-8')).decode('ascii'))
    return request


def refused(e):
    return isinstance(e, urllib.error.HTTPError) and e.code == 401


def problem(e):
    """What to write in the log when there is no video."""
    if not refused(e):
        return 'no video: %s' % e
    if a.login:
        return 'LOGIN REFUSED by the camera: check the name and password in %s' % a.login
    return 'LOGIN NEEDED: the camera asks for a password, and no login file is set (CAMERA_LOGIN)'


def frames(url):
    with urllib.request.urlopen(camera_request(url), timeout=10) as r:
        while True:
            line = r.readline()
            if not line:
                return
            if line.lower().startswith(b'content-length:'):
                size = int(line.split(b':')[1])
                r.readline()
                data = r.read(size)
                if len(data) != size:
                    return
                yield data


start = time.monotonic()
end = start + a.seconds
last = None
count = breaks = 0
longest = 0.0
report = start + 60
name = out = None
full = False
while time.monotonic() < end and not full:
    try:
        for data in frames(a.camera.rstrip('/') + '/stream'):
            now = time.monotonic()
            if shutil.disk_usage(a.out).free < a.keep_free_gb * 1e9:
                note('stopping: less than %g GB free on the disk' % a.keep_free_gb)
                full = True
                break
            if last is not None and now - last > 2:
                breaks += 1
                longest = max(longest, now - last)
                note('gap of %.1f s' % (now - last))
            last = now
            hour = time.strftime('%Y%m%d-%H') + '.mjpeg'
            if hour != name:
                if out:
                    out.close()
                name, out = hour, open(os.path.join(a.out, hour), 'ab')
                with open(os.path.join(a.out, 'sample.jpg'), 'wb') as s:
                    s.write(data)
            out.write(data)
            count += 1
            if now >= report:
                report += 60
                note('%d frames, %.1f per second, %d breaks' % (count, count / (now - start), breaks))
            if now >= end:
                break
        else:
            note('stream ended')
    except (OSError, ValueError, http.client.HTTPException) as e:
        note(problem(e))
    if time.monotonic() < end and not full:
        time.sleep(2)

if out:
    out.close()
silent = time.monotonic() - (last if last is not None else start)
note('finished: %d frames in %d s, %d breaks, longest %.1f s, silent for the last %.1f s'
     % (count, time.monotonic() - start, breaks, longest, silent))
