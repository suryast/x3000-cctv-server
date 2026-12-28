# Recorder settings. Change a value, then restart the recorder: ./start.sh restart
CAMERA=http://CAMERA_ADDRESS:8080   # the camera's address
CAMERA_LOGIN=     # file with one line, name:password, if the camera asks for a login
OUT=/mnt/recordings   # where recordings go
EXTERNAL=1        # 1 when OUT is on an external drive (needs a file OUT/.external-drive)
KEEP_DAYS=7       # days of person clips to keep
KEEP_HOURS=168    # hours of full video to keep (7 days)
KEEP_FREE_GB=5    # delete the oldest video when the disk has less than this free
QUALITY=20        # MP4 quality (x264 CRF): lower is sharper and larger
