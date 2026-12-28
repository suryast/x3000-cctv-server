# Guide for coding agents

The server side of Mini CCTV: a recorder and a web viewer for a Sony FDR-X3000.
The camera app lives in a separate repository, `x3000-cctv`. See `README.md`.

## Layout

| Path | What it is |
| --- | --- |
| `recorder/watch.py` | The everyday recorder: stream, person detection, clips, conversion, deletion. |
| `recorder/person.py` | Person detection (YOLOX-Nano on OpenCV). |
| `recorder/settings.sh`, `start.sh` | Settings and start, stop, status. |
| `recorder/record.py` | Plain recorder for stream tests. |
| `viewer/viewer.py` | The web app. Standard library only. |
| `viewer/design/` | The Yumday design system: tokens, components, fonts. |

`.gitignore` ignores everything and lists what is tracked. Add a new file there,
or git will not see it.

## The file layout is a contract

The viewer relies on how the recorder saves. Change both together.

- `clips/YYYYmmdd-HHMMSS.mp4` and `.jpg`; `full/YYYYmmdd-HHM0.mp4`, with `-2`,
  `-3` after a restart in the same 10 minutes.
- Names are UTC.
- A recording is ready when its `.mp4` exists and no same-named `.mjpeg` does.
- A file's modified time is the time of its last frame, and deletion goes by it.

## Checking a change

```sh
tests/run.sh
```

For the viewer's look, run it on a folder of made-up files and try it in a
narrow and a wide window. Follow `viewer/design/README.md`: use
the tokens, and add a new component to its table.

The tests fake the camera, the model and FFmpeg. Say what you ran on real
hardware and what you did not.

## Care

- Ask the owner before installing or restarting anything in the container, or
  contacting the camera. Do not interrupt a recording that is running.
- The host may run other home services, so keep work light.
- Target Alpine Linux: `sh`, not bash.

## Privacy and security

These are videos from inside a home, and the repository is meant to be public.

- Never commit footage, pictures from the camera, passwords, logs, model files,
  addresses, device names or personal email addresses. Use a GitHub noreply
  address for commits.
- Keep the viewer read-only, behind its password, and serving only recordings.
- Do not expose it to the internet.

## Licences

MIT, see `LICENSE`. The bundled fonts are OFL. YOLOX and OpenCV are Apache-2.0;
do not swap in AGPL models. FFmpeg is only run as a separate program.
