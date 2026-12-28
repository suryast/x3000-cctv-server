<img src="docs/logo.svg" alt="Mini CCTV server" width="480">

# Mini CCTV server

> Record a home action camera, keep a clip of each person and watch it all in your browser. Local only, no cloud.

The home-server side of [Mini CCTV](https://github.com/suryast/x3000-cctv), which
turns a Sony FDR-X3000 action camera into a local home CCTV. This repository
records the camera, keeps a clip of each person and shows the recordings in a
browser. Nothing leaves your home network. Unofficial, not affiliated with Sony.

![How the Mini CCTV server works](docs/how-it-works.svg)

| Folder | What it does |
| --- | --- |
| `recorder/` | Records the camera, keeps a clip of each person, deletes old video. |
| `viewer/` | A small web app to browse and play the recordings. |
| `viewer/design/` | The viewer's design system: [tokens and components](viewer/design/README.md). |

## Before you start

You need the camera running the Mini CCTV app on your network, an Alpine Linux
container or machine (tried setup: Alpine 3.24 on Proxmox, 2 cores, 4 GB RAM)
and a drive with room for the video, about 185 GB for seven days of full video.

## 1. Recorder

Follow [recorder/SETUP.md](recorder/SETUP.md): packages, the person-detection
model, the drive, the camera's address, then `./start.sh`.

| Saved | As | Kept |
| --- | --- | --- |
| A clip per person | `clips/YYYYmmdd-HHMMSS.mp4` and `.jpg` | 7 days |
| Everything | `full/YYYYmmdd-HHM0.mp4`, one per 10 minutes | 7 days |

Names are in UTC. When free space drops below 5 GB, the oldest video goes first.
Change these in `recorder/settings.sh`.

## 2. Viewer

It needs only Python, plus `tzdata` to show your local time.

```sh
apk add python3 tzdata
(umask 077; cat > viewer-password)    # type a password, Enter, then Ctrl-D
TZ=Area/City VIEWER_PASSWORD_FILE=viewer-password \
    python3 viewer/viewer.py --recordings /mnt/recordings
```

Open `http://CONTAINER_ADDRESS:8000` and enter the password, with any user name.

| Setting | Default | Meaning |
| --- | --- | --- |
| `VIEWER_PASSWORD_FILE` or `VIEWER_PASSWORD` | none, required | 8 characters or more. |
| `RECORDINGS` or `--recordings` | `/mnt/recordings` | The recorder's `OUT` folder. |
| `PORT` or `--port` | `8000` | |
| `HOST` or `--host` | `0.0.0.0` | Address to listen on. |
| `TZ` | the machine's | Without it or `tzdata`, times are UTC. |

The viewer only reads the recordings. To enforce that, run it as a user that
cannot write to them.

## Limits

- **Home network only.** The password crosses the network unencrypted, so never
  forward this port to the internet.
- The viewer starts at boot only through the recorder's optional
  [viewer.sh](recorder/viewer.sh.example).

## Tests

```sh
tests/run.sh
```

This runs every test and prints a coverage report, and GitHub runs it on each
push. It needs Python 3.9 or later and, on the first run, internet access. The
camera, the model and FFmpeg are faked, so it does not show that anything works
on real hardware. `viewer.sh.example` is not tested.

## Licence

[MIT](LICENSE). The fonts in `viewer/design/fonts/` are under the SIL Open Font
License. Third-party programs and the model you download keep their own
licences; see [recorder/SETUP.md](recorder/SETUP.md).
