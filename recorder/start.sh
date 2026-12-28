#!/bin/sh
# start.sh [start|stop|restart|status] - run the recorder in the background, using settings.sh
cd "$(dirname "$0")" || exit 1
. ./settings.sh

running() {
    [ -f watch.pid ] && grep -qa 'watch\.py' "/proc/$(cat watch.pid)/cmdline" 2>/dev/null
}

stop() {
    running || return 0
    kill "$(cat watch.pid)"
    while running; do sleep 1; done
}

start() {
    if running; then echo 'already running'; return; fi
    external=
    [ "$EXTERNAL" = 1 ] && external=--external
    setsid nohup python3 watch.py "$CAMERA" --out "$OUT" --keep-days "$KEEP_DAYS" \
        ${CAMERA_LOGIN:+--login "$CAMERA_LOGIN"} \
        --keep-hours "$KEEP_HOURS" --quality "$QUALITY" --keep-free-gb "$KEEP_FREE_GB" $external \
        >>watch.err 2>&1 </dev/null &
    echo $! >watch.pid
}

case "${1:-start}" in
    start) start ;;
    stop) stop ;;
    restart) stop; start ;;
    status) if running; then echo running; else echo stopped; fi; tail -n 5 watch.log ;;
    *) echo 'usage: start.sh [start|stop|restart|status]' >&2; exit 2 ;;
esac

# The viewer, if this machine has a viewer.sh (see viewer.sh.example).
case "${1:-start}" in
    start|restart) if [ -x ./viewer.sh ]; then ./viewer.sh; fi ;;
esac
