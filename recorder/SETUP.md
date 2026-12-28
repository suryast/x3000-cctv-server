# Recorder setup

Runs in an Alpine 3.24 LXC container on Proxmox (2 cores, 4 GB RAM), as an ordinary user.

1. As root in the container: `apk add python3 py3-opencv py3-numpy ffmpeg` (community repository enabled).
2. Copy these files to one folder, such as /home/cctv/cctv.
3. Download the person-detection model into `models/` (not included here):
   - YOLOX-Nano, https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx
   - Licence: Apache-2.0. 3659407 bytes.
   - SHA-256: c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d
4. Mount the recordings drive in the container at /mnt/recordings, writable by that user, and create
   the empty file /mnt/recordings/.external-drive on the drive. Without it nothing is recorded.
5. Put the camera's address in settings.sh (CAMERA_ADDRESS). It comes from DHCP, so reserve it on the router.
6. If the camera asks for a login, save it in a file beside the scripts and name that file in
   settings.sh as `CAMERA_LOGIN=camera-login`:

       (umask 077; cat > camera-login)    # type name:password, Enter, then Ctrl-D

   The file stays on this machine; git ignores it. A wrong or missing login shows in `watch.log` as
   `LOGIN REFUSED` or `LOGIN NEEDED`. Basic auth is not encrypted, so keep to your home network.
7. `./start.sh` to start; `./start.sh status|restart|stop`.

To start it at boot, on Alpine, as root (here the recorder's user is `cctv` and the scripts are in
`/home/cctv/cctv`):

    printf '#!/bin/sh\nsu cctv -s /bin/sh -c /home/cctv/cctv/start.sh\n' > /etc/local.d/cctv.start
    chmod +x /etc/local.d/cctv.start
    rc-update add local default

This passed a real restart. On Proxmox, also have the container start with the host: `pct set 100 -onboot 1`
(100 is the container's number).

To start the viewer along with the recorder, copy `viewer.sh.example` to `viewer.sh`, fill it in and
`chmod +x viewer.sh`.

The drive is bind-mounted with `pct set 100 -mp0 /mnt/cctv-drive,mp=/mnt/recordings`, and on the host it is
in /etc/fstab with `nofail`. In an unprivileged container, chown it on the host to the user's id plus 100000.

`record.py` is the plain recorder used for stream tests; `watch.py` is the everyday one.

Licences: YOLOX and OpenCV are Apache-2.0 (do not swap in AGPL Ultralytics YOLO). Alpine's FFmpeg is GPL
and is only run as a separate program.

## How recordings are saved

`watch.py` reads the camera's MJPEG stream and writes under OUT:

- `full/YYYYmmdd-HHM0.mp4`: everything, one file per 10-minute window (`-2`, `-3` added after a restart in the
  same window). It is `.mjpeg` while being written, then converted to H.264 MP4 at the real frame rate, so its
  length matches the clock. A hidden `.start` file holds the first frame's time until then. The `.mjpeg` is
  deleted only after the MP4's frame count checks out. An `.mp4` is ready when no same-named `.mjpeg` exists.
  The file's modification time is the time of its last frame.
- `clips/YYYYmmdd-HHMMSS.mp4` and `.jpg`: one per visit of a person (visits over 10 minutes are split).
  The time is when the person was detected; the video starts about 5 s earlier and ends 10 s after they
  were last seen. H.264 yuv420p, no audio, faststart. The JPG is the trigger frame, usable as a thumbnail.
- A clip with a same-named `.mjpeg` is still recording or converting; ignore its `.mp4` until the
  `.mjpeg` is gone. A leftover `.mjpeg` long afterwards means conversion failed or was interrupted.
- Names are in UTC. Log times are the container's local time.
- The log is `watch.log` beside the scripts, not on the drive.

Retention: KEEP_DAYS for clips, KEEP_HOURS for full video, and whenever free space is under KEEP_FREE_GB
the oldest file (of either kind) is deleted first. At 640x360, 10 frames a second, the MJPEG is about 1.1 GB an hour; the MP4 is much smaller (about a fifth at the default
QUALITY=20 on a still scene, not yet measured on a busy one).

Detection: a movement check about 4 times a second, then YOLOX-Nano (about 140 ms a frame on an i3-8109U).
MP4 quality is QUALITY in settings.sh (x264 CRF, default 20).
A score of 0.4 or more counts as a person. Tried only on a replay of saved frames so far.
