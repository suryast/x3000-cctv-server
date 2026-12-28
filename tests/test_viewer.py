import base64
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'viewer'))
import viewer


class ViewerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = os.path.join(cls.tmp.name, 'recordings')
        for folder in ('clips', 'full'):
            os.makedirs(os.path.join(cls.root, folder))
        for rel, data in [('clips/20260102-030405.mp4', b'0123456789'),
                          ('clips/20260102-030405.jpg', b'picture'),
                          ('clips/20260101-230000.mp4', b'late'),
                          ('full/20260102-0300.mjpeg', b'new'),
                          ('full/20260102-0300.mp4', b'half'),
                          ('full/20260102-0250.mjpeg', b'old'),
                          ('full/20260102-0240.mp4', b'done'),
                          ('full/20260102-0240-2.mp4', b'again'),
                          ('.external-drive', b''),
                          ('record.log', b'log'),
                          ('../outside.mp4', b'secret')]:
            with open(os.path.join(cls.root, rel), 'wb') as f:
                f.write(data)
        os.utime(os.path.join(cls.root, 'full/20260102-0250.mjpeg'), (0, 0))
        os.symlink(os.path.join(cls.tmp.name, 'outside.mp4'),
                   os.path.join(cls.root, 'clips', '20260103-000000.mp4'))
        os.environ['TZ'] = 'UTC-11'  # POSIX form for eleven hours ahead of UTC
        time.tzset()

        class Quiet(viewer.Handler):
            root, password = cls.root, 'test-password'

            def log_message(self, *args):
                pass

        cls.server = viewer.Server(('127.0.0.1', 0), Quiet)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def get(self, path, password='test-password', headers=None):
        req = urllib.request.Request(
            'http://127.0.0.1:%d%s' % (self.server.server_port, path), headers=headers or {})
        if password:
            token = base64.b64encode(('me:' + password).encode()).decode()
            req.add_header('Authorization', 'Basic ' + token)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_password_needed(self):
        self.assertEqual(self.get('/', password=None)[0], 401)
        self.assertEqual(self.get('/file/clips/20260102-030405.mp4', password='wrong')[0], 401)

    def test_days_and_times_are_local(self):
        status, body = self.get('/')
        self.assertEqual(status, 200)
        # 03:04:05 and the day before's 23:00 UTC are both 2 January here.
        self.assertLess(body.index(b'14:04:05'), body.index(b'10:00:00'))
        self.assertNotIn(b'day=2026-01-01', body)
        self.assertIn(b'/file/clips/20260102-030405.jpg', body)
        self.assertNotIn(b'20260103', body)

    def test_full_video_states(self):
        body = self.get('/?show=full')[1]
        self.assertIn(b'>14:00</span><span class="badge badge-pending">Not ready yet', body)
        self.assertNotIn(b'20260102-0300', body)
        self.assertIn(b'/file/full/20260102-0250.mjpeg" download', body)
        self.assertIn(b'/file/full/20260102-0240.mp4" data-play', body)
        self.assertLess(body.index(b'>13:40 (part 2)<'), body.index(b'>13:40<'))

    def test_design_system_is_in_the_page(self):
        body = self.get('/')[1]
        self.assertIn(b'--accent-primary:', body)
        self.assertIn(b'.card-picture', body)
        self.assertIn(b'class="day-fri" aria-current="page"', body)  # 2 January 2026
        for name in viewer.FONTS:
            status, font = self.get('/font/' + name)
            self.assertEqual((status, font[:4]), (200, b'wOF2'))
        self.assertEqual(self.get('/font/OFL-space-grotesk.txt')[0], 404)
        self.assertEqual(self.get('/font/' + viewer.FONTS[0], password=None)[0], 401)

    def test_ranges(self):
        url = '/file/clips/20260102-030405.mp4'
        self.assertEqual(self.get(url), (200, b'0123456789'))
        for value, expected in [('bytes=2-4', b'234'), ('bytes=7-', b'789'), ('bytes=-2', b'89')]:
            self.assertEqual(self.get(url, headers={'Range': value}), (206, expected))
        self.assertEqual(self.get(url, headers={'Range': 'bytes=20-'})[0], 416)

    def test_only_recordings_are_served(self):
        for path in ['/file/../outside.mp4', '/file/clips/../../outside.mp4',
                     '/file/clips/%2e%2e', '/file/%2Fetc%2Fpasswd',
                     '/file/clips/20260103-000000.mp4', '/file/record.log',
                     '/file/.external-drive']:
            self.assertEqual(self.get(path)[0], 404, path)

    def test_empty_folder_and_unknown_pages(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertIn('No recordings yet', viewer.page(empty, 'nonsense', ''))
        self.assertEqual(self.get('/nothing')[0], 404)
        self.assertEqual(self.get('/?show=full&day=1999-01-01')[0], 200)

    def test_head_and_bad_logins(self):
        url = '/file/clips/20260102-030405.mp4'
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.server.server_port, url),
                                     method='HEAD')
        req.add_header('Authorization', 'Basic ' + base64.b64encode(b'me:test-password').decode())
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual((r.headers['Content-Length'], r.read()), ('10', b''))
        for header in ('Basic !!!', 'Basic ' + base64.b64encode(b'nocolon').decode(), 'Bearer x'):
            self.assertEqual(self.get('/', password=None, headers={'Authorization': header})[0], 401)


class HelpersTest(unittest.TestCase):
    def test_ranges_that_are_ignored(self):
        for header in (None, '', 'bytes=-', 'bytes=0-1,3-4', 'items=0-1'):
            self.assertIsNone(viewer.byte_range(header, 10))
        self.assertIs(viewer.byte_range('bytes=5-2', 10), False)

    def test_sizes_and_times(self):
        self.assertEqual([viewer.human(n) for n in (2, 9000, 5e6, 3e9)],
                         ['2 B', '9 KB', '5 MB', '3.0 GB'])
        self.assertIsNone(viewer.parse_utc('20261399-000000'))

    def test_password_sources(self):
        with tempfile.NamedTemporaryFile('w') as f:
            f.write('from-a-file\nignored\n')
            f.flush()
            with mock.patch.dict(os.environ, {'VIEWER_PASSWORD_FILE': f.name}):
                self.assertEqual(viewer.read_password(), 'from-a-file')
        with mock.patch.dict(os.environ, {'VIEWER_PASSWORD': 'from-env'}, clear=True):
            self.assertEqual(viewer.read_password(), 'from-env')

    def test_start_up(self):
        with tempfile.TemporaryDirectory() as root:
            args = ['viewer.py', '--recordings', root, '--port', '0']
            with mock.patch.object(sys, 'argv', args):
                with mock.patch.dict(os.environ, {'VIEWER_PASSWORD': 'short'}, clear=True):
                    self.assertRaises(SystemExit, viewer.main)
                with mock.patch.dict(os.environ, {'VIEWER_PASSWORD': 'long-enough'}, clear=True):
                    with mock.patch.object(viewer, 'Server') as server, mock.patch('builtins.print'):
                        viewer.main()
                    server.return_value.serve_forever.assert_called_once_with()
                    with mock.patch.object(sys, 'argv', args[:2] + [root + '/missing']):
                        self.assertRaises(SystemExit, viewer.main)


if __name__ == '__main__':
    unittest.main()
