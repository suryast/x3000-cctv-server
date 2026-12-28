"""Tests for the recorder. The camera, the model and FFmpeg are all faked."""
import base64
import collections
import io
import os
import runpy
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RECORDER = os.path.join(HERE, '..', 'recorder')
sys.path.insert(0, RECORDER)
import person  # noqa: E402

WATCH = os.path.join(RECORDER, 'watch.py')


def jpeg(shade):
    return cv2.imencode('.jpg', np.full((90, 160, 3), shade, np.uint8))[1].tobytes()


def mjpeg(*frames):
    return b''.join(b'--f\r\nContent-Length: %d\r\n\r\n%s\r\n' % (len(f), f) for f in frames)


def fake_ffmpeg(folder, fail=False):
    """Stand-ins that copy the input, and report as many frames as it holds."""
    scripts = {
        'ffmpeg': 'import sys, shutil\n%s\nshutil.copy(sys.argv[sys.argv.index("-i")+1], sys.argv[-1])\n'
                  % ('sys.exit(1)' if fail else ''),
        'ffprobe': 'import sys\nprint(open(sys.argv[-1], "rb").read().count(b"\\xff\\xd8\\xff"))\n',
    }
    for name, body in scripts.items():
        path = os.path.join(folder, name)
        with open(path, 'w') as f:
            f.write('#!%s\n%s' % (sys.executable, body))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return folder + os.pathsep + os.environ['PATH']


class Once:
    """In place of the stop event: lets a worker loop run one pass."""

    def __init__(self):
        self.passes = [False, True]

    def wait(self, _):
        return self.passes.pop(0)

    def is_set(self):
        return False


class WatchFunctionsTest(unittest.TestCase):
    """watch.py is a script, so load everything above its main loop."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = self.tmp.name
        with open(WATCH) as f:
            source = f.read().split('\nsignal.signal(')[0]
        real_open = open

        def redirected(path, *args, **kwargs):  # keep watch.log out of the source tree
            if str(path).endswith('watch.log'):
                path = os.path.join(self.out, 'watch.log')
            return real_open(path, *args, **kwargs)

        self.w = {'__name__': 'watch', '__file__': WATCH}
        with mock.patch.object(sys, 'argv', ['watch.py', 'http://camera', '--out', self.out]), \
                mock.patch('builtins.open', redirected):
            exec(compile(source, WATCH, 'exec'), self.w)
        self.addCleanup(self.w['log'].close)
        quiet = mock.patch('builtins.print')
        quiet.start()
        self.addCleanup(quiet.stop)
        self.w['wait_for_drive']()

    def path(self, *parts):
        return os.path.join(self.out, *parts)

    def make(self, rel, data=b'x', age=0):
        with open(self.path(rel), 'wb') as f:
            f.write(data)
        then = time.time() - age
        os.utime(self.path(rel), (then, then))
        return self.path(rel)

    def files(self, folder):
        return sorted(os.listdir(self.path(folder)))

    def test_old_video_is_deleted(self):
        self.make('full/20260101-0000.mp4', age=7 * 3600)
        self.make('full/20260101-0010.mjpeg', age=7 * 3600)
        self.make('full/.20260101-0010.start', age=7 * 3600)
        self.make('full/20260102-0000.mp4')
        self.make('clips/20260101-000000.mp4', age=8 * 86400)
        self.make('clips/20260102-000000.mp4', age=86400)
        self.w['a'].keep_free_gb = 0
        self.w['prune']()
        self.assertEqual(self.files('full'), ['20260102-0000.mp4'])
        self.assertEqual(self.files('clips'), ['20260102-000000.mp4'])

    def test_oldest_goes_first_when_space_is_low(self):
        self.make('clips/old.mp4', age=100)
        self.make('full/newer.mp4', age=50)
        self.make('full/newest.mp4')
        free = iter([0, 0, 10 ** 12])
        usage = collections.namedtuple('usage', 'free')
        with mock.patch('shutil.disk_usage', lambda _: usage(next(free))):
            self.w['prune']()
        self.assertEqual((self.files('clips'), self.files('full')), ([], ['newest.mp4']))

    def test_conversion_keeps_the_mjpeg_unless_it_checks_out(self):
        source = self.make('clips/a.mjpeg', jpeg(0) * 3, age=60)
        with mock.patch.dict(os.environ, {'PATH': fake_ffmpeg(self.out, fail=True)}):
            self.assertFalse(self.w['convert'](source, 3, 2))
        with mock.patch.dict(os.environ, {'PATH': fake_ffmpeg(self.out)}):
            self.assertFalse(self.w['convert'](source, 100, 2))  # frames went missing
            self.assertTrue(os.path.exists(source))
            ended = os.path.getmtime(source)
            self.w['a'].quality = 23
            with mock.patch('subprocess.Popen', wraps=subprocess.Popen) as popen:
                self.assertTrue(self.w['convert'](source, 3, 2))
            command = popen.call_args_list[0][0][0]
            self.assertEqual(command[command.index('-crf') + 1], '23')
        self.assertEqual(self.files('clips'), ['a.mp4'])
        self.assertAlmostEqual(os.path.getmtime(self.path('clips/a.mp4')), ended, places=2)

    def test_finished_full_files_are_converted(self):
        self.make('full/20260101-0000.mjpeg', jpeg(0) * 4)
        self.make('full/.20260101-0000.start', str(time.time() - 1).encode())
        self.make('full/20260101-0010.mjpeg', jpeg(0))  # no start time: reported, kept
        current = 'full/%s.mjpeg' % self.w['window']()
        self.make(current, jpeg(0), age=-1)
        self.w['stopping'] = Once()
        with mock.patch.dict(os.environ, {'PATH': fake_ffmpeg(self.out)}):
            self.w['convert_full']()
        self.assertIn('20260101-0000.mp4', self.files('full'))
        self.assertIn('20260101-0010.mjpeg', self.files('full'))
        self.assertIn(os.path.basename(current), self.files('full'))

    def test_clip_queue_reports_failures(self):
        self.w['clips_to_convert'].put((self.path('clips/gone.mjpeg'), 1, 1))
        self.w['clips_to_convert'].put(None)
        with mock.patch.dict(os.environ, {'PATH': fake_ffmpeg(self.out, fail=True)}):
            self.w['convert_clips']()
        self.assertIn('could not convert', open(self.path('watch.log')).read())

    def test_waits_for_the_external_drive(self):
        self.w['a'].external = True
        with mock.patch('time.sleep', lambda _: self.make('.external-drive')):
            self.w['wait_for_drive']()
        self.assertIn('NOT RECORDING', open(self.path('watch.log')).read())

    def test_looks_for_a_person_only_when_something_moves(self):
        class Stop(Exception):
            pass

        detector = mock.Mock()
        detector.detect.return_value = (0.9, (0, 0, 1, 1))
        self.w['PersonDetector'] = lambda: detector
        looker = self.w['Looker']()
        feed = [jpeg(0), jpeg(0), jpeg(200), b'not a picture']

        def next_frame(*_):
            if not feed:
                raise Stop
            looker.newest = feed.pop(0)

        looker.ready = mock.Mock(wait=next_frame)
        with mock.patch('time.sleep'):
            self.assertRaises(Stop, looker.run)
        self.assertEqual(detector.detect.call_count, 1)
        self.assertEqual(looker.seen[1], 0.9)


class Camera(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        try:
            for i in range(10000):
                self.wfile.write(mjpeg(jpeg(0 if i % 2 else 200)))
                time.sleep(0.02)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class WatchRunTest(unittest.TestCase):
    def test_records_a_visit_and_the_full_video(self):
        camera = ThreadingHTTPServer(('127.0.0.1', 0), Camera)
        camera.daemon_threads = True
        threading.Thread(target=camera.serve_forever, daemon=True).start()
        self.addCleanup(camera.server_close)
        self.addCleanup(camera.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            # A detector that always sees someone, and a log outside the source tree.
            start = textwrap.dedent('''
                import builtins, runpy, sys, types
                class PersonDetector:
                    def detect(self, image):
                        return 0.9, (0, 0, 1, 1)
                sys.modules['person'] = types.SimpleNamespace(PersonDetector=PersonDetector)
                real_open = builtins.open
                def redirected(path, *a, **k):
                    if str(path).endswith('watch.log'):
                        path = %r
                    return real_open(path, *a, **k)
                builtins.open = redirected
                sys.argv = ['watch.py'] + sys.argv[1:]
                runpy.run_path(%r, run_name='__main__')
            ''') % (os.path.join(tmp, 'watch.log'), WATCH)
            out = os.path.join(tmp, 'out')
            process = subprocess.Popen(
                [sys.executable, '-c', start, 'http://127.0.0.1:%d' % camera.server_port,
                 '--out', out, '--keep-free-gb', '0'],
                env=dict(os.environ, PATH=fake_ffmpeg(tmp)), stdout=subprocess.DEVNULL)
            self.addCleanup(process.kill)
            clips = os.path.join(out, 'clips')
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and not (
                    os.path.isdir(clips) and any(f.endswith('.mjpeg') for f in os.listdir(clips))):
                time.sleep(0.1)
            time.sleep(0.5)
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(20), 0)
            self.assertEqual(sorted(os.path.splitext(f)[1] for f in os.listdir(clips)),
                             ['.jpg', '.mp4'])
            full = os.listdir(os.path.join(out, 'full'))
            self.assertTrue(any(f.endswith('.mjpeg') for f in full), full)


class LockedCamera(Camera):
    """Asks for the login me:s3cret."""

    def do_GET(self):
        if self.headers.get('Authorization') != 'Basic ' + base64.b64encode(b'me:s3cret').decode():
            self.send_response(401)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(mjpeg(b'picture'))


class LoginTest(unittest.TestCase):
    def setUp(self):
        camera = ThreadingHTTPServer(('127.0.0.1', 0), LockedCamera)
        threading.Thread(target=camera.serve_forever, daemon=True).start()
        self.addCleanup(camera.server_close)
        self.addCleanup(camera.shutdown)
        self.url = 'http://127.0.0.1:%d' % camera.server_port
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def login(self, line):
        path = os.path.join(self.tmp.name, 'camera-login')
        with open(path, 'w') as f:
            f.write(line)
        return path

    def record(self, *extra):
        out = os.path.join(self.tmp.name, 'out')
        argv = ['record.py', self.url, '--out', out, '--seconds', '1', '--keep-free-gb', '0']
        with mock.patch.object(sys, 'argv', argv + list(extra)), mock.patch('builtins.print'):
            runpy.run_path(os.path.join(RECORDER, 'record.py'))
        with open(os.path.join(out, 'record.log')) as f:
            return f.read()

    def test_logs_in(self):
        log = self.record('--login', self.login('me:s3cret\n'))
        self.assertNotIn('LOGIN', log)
        self.assertNotIn('finished: 0 frames', log)

    def test_says_when_the_login_is_refused_without_showing_it(self):
        log = self.record('--login', self.login('me:wrong-password\n'))
        self.assertIn('LOGIN REFUSED', log)
        self.assertNotIn('wrong-password', log)

    def test_says_when_a_login_is_needed_or_the_file_is_bad(self):
        self.assertIn('LOGIN NEEDED', self.record())
        log = self.record('--login', self.login('just-a-password\n'))
        self.assertIn('needs one line, name:password', log)
        self.assertNotIn('just-a-password', log)

    def test_watch_says_so_once(self):
        log = os.path.join(self.tmp.name, 'watch.log')
        start = textwrap.dedent('''
            import builtins, runpy, sys, types
            sys.modules['person'] = types.SimpleNamespace(PersonDetector=object)
            real_open = builtins.open
            def redirected(path, *a, **k):
                if str(path).endswith('watch.log'):
                    path = %r
                return real_open(path, *a, **k)
            builtins.open = redirected
            sys.argv = ['watch.py'] + sys.argv[1:]
            runpy.run_path(%r, run_name='__main__')
        ''') % (log, WATCH)
        process = subprocess.Popen(
            [sys.executable, '-c', start, self.url, '--out', os.path.join(self.tmp.name, 'w'),
             '--login', self.login('me:wrong-password\n')], stdout=subprocess.DEVNULL)
        self.addCleanup(process.kill)
        time.sleep(5)  # long enough for a second try
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(20), 0)
        with open(log) as f:
            text = f.read()
        self.assertEqual(text.count('LOGIN REFUSED'), 1, text)
        self.assertNotIn('wrong-password', text)


class StartTest(unittest.TestCase):
    def test_runs_viewer_sh_on_start_and_restart_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('start.sh', 'settings.sh'):
                shutil.copy(os.path.join(RECORDER, name), tmp)
            viewer = os.path.join(tmp, 'viewer.sh')
            with open(viewer, 'w') as f:
                f.write('#!/bin/sh\necho ran >>ran\n')
            # A stand-in so that no recorder is started.
            with open(os.path.join(tmp, 'setsid'), 'w') as f:
                f.write('#!/bin/sh\n')
            os.chmod(os.path.join(tmp, 'setsid'), 0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ['PATH'])

            def ran(command):
                subprocess.run(['sh', os.path.join(tmp, 'start.sh'), command], env=env,
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                path = os.path.join(tmp, 'ran')
                return len(open(path).readlines()) if os.path.exists(path) else 0

            self.assertEqual(ran('start'), 0)  # not executable
            os.chmod(viewer, 0o755)
            self.assertEqual([ran(c) for c in ('start', 'restart', 'stop')], [1, 2, 2])


class RecordTest(unittest.TestCase):
    """record.py with a pretend clock, so that gaps and minutes pass at once."""

    def run_record(self, replies, seconds, free=10 ** 12):
        clock = [0.0]

        def tick(step=0.0):
            clock[0] += step
            return clock[0]

        def urlopen(request, timeout):
            tick(30)
            reply = replies.pop(0) if replies else OSError('camera off')
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(reply)

        usage = collections.namedtuple('usage', 'free')
        with tempfile.TemporaryDirectory() as out:
            argv = ['record.py', 'http://camera', '--out', out, '--seconds', str(seconds)]
            with mock.patch.object(sys, 'argv', argv), mock.patch('builtins.print'), \
                    mock.patch('time.monotonic', tick), mock.patch('time.sleep', tick), \
                    mock.patch('urllib.request.urlopen', urlopen), \
                    mock.patch.object(shutil, 'disk_usage', lambda _: usage(free)):
                runpy.run_path(os.path.join(RECORDER, 'record.py'))
            with open(os.path.join(out, 'record.log')) as f:
                return f.read()

    def test_notes_gaps_and_outages(self):
        log = self.run_record([mjpeg(b'one', b'two'), mjpeg(b'three'), OSError('refused'),
                               b'Content-Length: 9\r\n\r\nshort'], seconds=150)
        for words in ('stream ended', 'gap of', 'no video: refused', 'frames,', 'finished: 3 frames'):
            self.assertIn(words, log)

    def test_stops_before_the_disk_is_full(self):
        self.assertIn('stopping: less than', self.run_record([mjpeg(b'one')], 150, free=0))


class PersonTest(unittest.TestCase):
    def detector(self, rows):
        net = mock.Mock()
        net.forward.return_value = rows[None]
        with mock.patch('cv2.dnn.readNetFromONNX', return_value=net):
            return person.PersonDetector('model.onnx')

    def test_returns_the_likeliest_box_in_picture_pixels(self):
        rows = np.zeros((3549, 85), np.float32)
        rows[0, :6] = [1, 1, 0, 0, 0.9, 0.8]
        score, box = self.detector(rows).detect(np.zeros((416, 832, 3), np.uint8))
        self.assertAlmostEqual(score, 0.72, places=5)
        self.assertEqual(box, (8, 8, 16, 16))  # half-size input, stride 8

    def test_nobody(self):
        rows = np.zeros((3549, 85), np.float32)
        image = np.zeros((90, 160, 3), np.uint8)
        self.assertEqual(self.detector(rows).detect(image), (0.0, None))


if __name__ == '__main__':
    unittest.main()
