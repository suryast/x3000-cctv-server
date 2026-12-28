#!/usr/bin/env python3
"""Record the camera and keep a clip whenever a person appears.

watch.py http://CAMERA:8080 --out DIR

DIR/clips  one MP4 and one JPEG (the frame that triggered it) per visit, for 7 days
DIR/full   everything, one file per 10 minutes: MJPEG while it is being written, then MP4

A video is ready when no .mjpeg of the same name exists. Names are in UTC.
"""
import argparse
import base64
import collections
import http.client
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import cv2
import numpy as np

from person import PersonDetector

p = argparse.ArgumentParser()
p.add_argument('camera', help='address of the camera app, e.g. http://CAMERA_ADDRESS:8080')
p.add_argument('--out', default='recordings/watch')
p.add_argument('--login', help='file with one line, name:password, if the camera asks for it')
p.add_argument('--threshold', type=float, default=0.4, help='person score needed, 0 to 1')
p.add_argument('--before', type=float, default=5, help='seconds kept before a person appears')
p.add_argument('--after', type=float, default=10, help='seconds kept after they are last seen')
p.add_argument('--keep-hours', type=float, default=6, help='hours of full video to keep')
p.add_argument('--keep-days', type=float, default=7, help='days of person clips to keep')
p.add_argument('--quality', type=int, default=20,
               help='x264 CRF of the MP4s: lower is sharper and larger')
p.add_argument('--keep-free-gb', type=float, default=5,
               help='delete the oldest video when the disk has less than this free')
p.add_argument('--external', action='store_true',
               help='DIR is on an external drive: record only while the file DIR/.external-drive is there')
a = p.parse_args()

CLIPS = os.path.join(a.out, 'clips')
FULL = os.path.join(a.out, 'full')
MARKER = os.path.join(a.out, '.external-drive')
# The log stays beside this script, so that it can still be written when the drive is missing.
log = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'watch.log'), 'a', buffering=1)


def note(line):
    line = '%s %s' % (time.strftime('%F %T'), line)
    print(line, flush=True)
    log.write(line + '\n')


def wait_for_drive():
    """Never fill the system disk because the external drive is not mounted."""
    if a.external and not os.path.exists(MARKER):
        note('NOT RECORDING: the external drive is not there (no %s)' % MARKER)
        while not os.path.exists(MARKER):
            time.sleep(10)
        note('the external drive is back')
    os.makedirs(CLIPS, exist_ok=True)
    os.makedirs(FULL, exist_ok=True)


class DriveGone(Exception):
    pass


class Looker(threading.Thread):
    """Looks at the newest frame: first for movement, then for a person."""

    def __init__(self):
        super().__init__(daemon=True)
        self.detector = PersonDetector()
        self.newest = None
        self.ready = threading.Event()
        self.seen = None                # (time, score, jpeg) of the last person

    def offer(self, jpeg):
        self.newest = jpeg
        self.ready.set()

    def run(self):
        previous = None
        moved = float('-inf')
        while True:
            self.ready.wait()
            self.ready.clear()
            started = time.monotonic()
            jpeg = self.newest
            try:
                image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                grey = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(image, (160, 90)),
                                                     cv2.COLOR_BGR2GRAY), (5, 5), 0)
                if previous is not None and np.mean(cv2.absdiff(grey, previous) > 20) > 0.005:
                    moved = started
                previous = grey
                recently = self.seen and started - self.seen[0] < a.after
                # Someone standing still makes no movement, so keep looking during a visit.
                if started - moved < 3 or recently:
                    score = self.detector.detect(image)[0]
                    if score >= a.threshold:
                        self.seen = (started, score, jpeg)
            except cv2.error as e:
                note('could not examine a frame: %s' % e)
            time.sleep(max(0, 0.25 - (time.monotonic() - started)))


def window():
    """Name of the full-video file for the current 10 minutes."""
    return time.strftime('%Y%m%d-%H%M', time.gmtime())[:-1] + '0'


def start_file(mjpeg):
    """Where the time of a full file's first frame is kept until it is converted."""
    folder, name = os.path.split(mjpeg)
    return os.path.join(folder, '.' + name[:-6] + '.start')


def count_frames(path):
    count, tail = 0, b''
    with open(path, 'rb') as f:
        while True:
            block = f.read(1 << 20)
            if not block:
                return count
            count += (tail + block).count(b'\xff\xd8\xff')
            tail = block[-2:]


encoding = {}                           # thread -> its running ffmpeg


def convert(mjpeg, frames, seconds):
    """Make an MP4 as long as the recording took; delete the MJPEG only once it checks out."""
    mp4 = mjpeg[:-6] + '.mp4'
    rate = frames / seconds if seconds > 1 and frames > 1 else 10
    process = encoding[threading.current_thread()] = subprocess.Popen(
        ['nice', '-n', '19', 'ffmpeg', '-loglevel', 'error', '-y', '-f', 'mjpeg',
         '-framerate', '%.4f' % rate, '-i', mjpeg, '-c:v', 'libx264', '-preset', 'veryfast',
         '-crf', str(a.quality), '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-threads', '1', mp4],
        start_new_session=True)
    if process.wait() != 0:
        return False
    found = subprocess.run(
        ['ffprobe', '-v', 'error', '-count_packets', '-select_streams', 'v:0',
         '-show_entries', 'stream=nb_read_packets', '-of', 'csv=p=0', mp4],
        capture_output=True, text=True).stdout.strip()
    if not found.isdigit() or int(found) < frames * 0.99:
        return False
    ended = os.path.getmtime(mjpeg)
    os.utime(mp4, (ended, ended))       # retention goes by when it was recorded
    os.remove(mjpeg)
    return True


clips_to_convert = queue.Queue()


def convert_clips():
    while True:
        item = clips_to_convert.get()
        if item is None:
            return
        try:
            if not convert(*item):
                note('could not convert %s, kept as it is' % item[0])
        except OSError as e:
            note('could not convert %s: %s' % (item[0], e))


stopping = threading.Event()


def convert_full():
    """Convert each finished 10-minute file, including any left by an earlier run."""
    failed = set()
    while not stopping.wait(10):
        try:
            if a.external and not os.path.exists(MARKER):
                continue
            for path in oldest(FULL, '.mjpeg'):
                if stopping.is_set():
                    return
                if path in failed or os.path.basename(path).startswith(window()):
                    continue
                with open(start_file(path)) as f:
                    began = float(f.read())
                seconds = os.path.getmtime(path) - began
                started = time.monotonic()
                if convert(path, count_frames(path), seconds):
                    os.remove(start_file(path))
                    note('converted %s in %.0f s' % (os.path.basename(path), time.monotonic() - started))
                elif not stopping.is_set():
                    failed.add(path)
                    note('could not convert %s, kept as it is' % path)
        except (OSError, ValueError) as e:
            note('could not convert full video: %s' % e)


def oldest(folder, endings):
    return sorted((os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(endings)),
                  key=os.path.getmtime)


def prune():
    now = window()
    full_video = [f for f in oldest(FULL, ('.mjpeg', '.mp4'))
                  if not os.path.basename(f).startswith(now)]
    clips = oldest(CLIPS, ('.mp4', '.jpg', '.mjpeg'))
    for files, seconds in ((full_video, a.keep_hours * 3600), (clips, a.keep_days * 86400)):
        for f in files:
            if time.time() - os.path.getmtime(f) > seconds:
                remove(f)
    # Short of space: the oldest goes first, whether it is full video or a clip.
    spare = [f for f in full_video + oldest(CLIPS, ('.mp4', '.jpg')) if os.path.exists(f)]
    for f in sorted(spare, key=os.path.getmtime):
        if shutil.disk_usage(a.out).free >= a.keep_free_gb * 1e9:
            break
        note('low on space, deleting %s' % f)
        remove(f)


def remove(path):
    for f in (path, start_file(path) if path.endswith('.mjpeg') else None):
        if f:
            try:
                os.remove(f)
            except FileNotFoundError:
                pass


class Clip:
    def __init__(self, before, score, trigger):
        name = os.path.join(CLIPS, time.strftime('%Y%m%d-%H%M%S', time.gmtime()))
        with open(name + '.jpg', 'wb') as f:
            f.write(trigger)
        self.path = name + '.mjpeg'
        self.file = open(self.path, 'wb')
        self.first = self.last = before[0][0]
        self.count = 0
        for when, jpeg in before:
            self.add(when, jpeg)
        note('person (score %.2f): saving %s' % (score, name))

    def add(self, when, jpeg):
        self.file.write(jpeg)
        self.last = when
        self.count += 1

    def close(self):
        self.file.close()
        note('visit over after %.0f s' % (self.last - self.first))
        clips_to_convert.put((self.path, self.count, self.last - self.first))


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


def stop(*_):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, stop)
cv2.setNumThreads(1)
looker = Looker()
looker.start()
clip_worker = threading.Thread(target=convert_clips, daemon=True)
full_worker = threading.Thread(target=convert_full, daemon=True)
clip_worker.start()
full_worker.start()
ring = collections.deque()
clip = full = None
full_path = None
next_prune = 0
silent_since = None
login_refused = False
note('watching %s' % a.camera)
try:
    while True:
        try:
            wait_for_drive()
            prune()
            for jpeg in frames(a.camera.rstrip('/') + '/stream'):
                now = time.monotonic()
                if silent_since is not None:
                    note('video back after %.0f s' % (now - silent_since))
                    silent_since = None
                looker.offer(jpeg)

                stamp = window()
                if full_path is None or not os.path.basename(full_path).startswith(stamp):
                    if full:
                        full.close()
                    # Never overwrite a finished MP4, as after a restart in the same 10 minutes.
                    name, n = stamp, 1
                    while os.path.exists(os.path.join(FULL, name + '.mp4')) and \
                            not os.path.exists(os.path.join(FULL, name + '.mjpeg')):
                        n += 1
                        name = '%s-%d' % (stamp, n)
                    full_path = os.path.join(FULL, name + '.mjpeg')
                    if not os.path.exists(start_file(full_path)):
                        with open(start_file(full_path), 'w') as f:
                            f.write(str(time.time()))
                    full = open(full_path, 'ab')
                full.write(jpeg)
                if now >= next_prune:
                    if a.external and not os.path.exists(MARKER):
                        raise DriveGone
                    next_prune = now + 5
                    prune()

                ring.append((now, jpeg))
                while now - ring[0][0] > a.before:
                    ring.popleft()
                seen = looker.seen
                visiting = seen is not None and now - seen[0] < a.after
                if clip:
                    clip.add(now, jpeg)
                    # Ten minutes at most, so a long visit can be watched while it goes on.
                    if not visiting or now - clip.first > 600:
                        clip.close()
                        clip = None
                        ring.clear()
                elif visiting:
                    clip = Clip(ring, seen[1], seen[2])
            raise OSError('stream ended')
        except DriveGone:
            for f in (clip and clip.file, full):
                if f:
                    try:
                        f.close()
                    except OSError:
                        pass
            clip = full = full_path = None
            ring.clear()
        except (OSError, ValueError, http.client.HTTPException) as e:
            # Report once, not on every retry, unless a refused login is the new cause.
            if silent_since is None or refused(e) != login_refused:
                silent_since = silent_since or time.monotonic()
                login_refused = refused(e)
                note(problem(e))
            if clip:
                clip.close()
                clip = None
            ring.clear()
            time.sleep(2)
except KeyboardInterrupt:
    pass
finally:
    if clip:
        clip.close()
    if full:
        full.close()
    # Finish the short clips. A full file half converted is redone at the next start.
    stopping.set()
    if full_worker in encoding and encoding[full_worker].poll() is None:
        encoding[full_worker].terminate()
    clips_to_convert.put(None)
    clip_worker.join()
    full_worker.join(10)
    note('stopped')
    sys.stdout.flush()
