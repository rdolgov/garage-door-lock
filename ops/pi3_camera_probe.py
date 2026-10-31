"""One-shot Pi inventory and camera test; executed remotely over existing SSH."""
import base64
import getpass
import glob
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import tempfile


def run(argv, timeout=10):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"command": argv, "exit_code": result.returncode,
                "stdout": result.stdout[-16000:], "stderr": result.stderr[-4000:]}
    except Exception as exc:
        return {"command": argv, "error": str(exc)}


def text_file(path):
    try:
        return Path(path).read_text().replace("\x00", "").strip()
    except OSError:
        return None


tools = {name: shutil.which(name) for name in (
    "rpicam-hello", "libcamera-hello", "rpicam-still", "libcamera-still",
    "raspistill", "v4l2-ctl", "cam", "lsusb", "vcgencmd", "ffmpeg")}
facts = {
    "hostname": socket.gethostname(), "login": getpass.getuser(),
    "model": text_file("/proc/device-tree/model"),
    "os_release": text_file("/etc/os-release"),
    "kernel": platform.release(), "architecture": platform.machine(),
    "memory": text_file("/proc/meminfo"), "identity": run(["id"]),
    "tools": tools, "devices": [], "camera_lists": [],
}
for pattern in ("/dev/video*", "/dev/media*", "/dev/v4l-subdev*", "/dev/v4l/by-id/*"):
    for name in sorted(glob.glob(pattern)):
        item = Path(name)
        info = item.stat()
        facts["devices"].append({"path": name, "target": str(item.resolve()),
                                 "mode": oct(info.st_mode & 0o777),
                                 "gid": info.st_gid,
                                 "readable": os.access(name, os.R_OK),
                                 "writable": os.access(name, os.W_OK)})
for name in ("rpicam-hello", "libcamera-hello"):
    if tools[name]:
        facts["camera_lists"].append(run([tools[name], "--list-cameras"]))
        break
if tools["v4l2-ctl"]:
    facts["v4l2_devices"] = run([tools["v4l2-ctl"], "--list-devices"])
if tools["cam"]:
    facts["libcamera_devices"] = run([tools["cam"], "-l"])
if tools["lsusb"]:
    facts["usb_devices"] = run([tools["lsusb"]])
if tools["vcgencmd"]:
    facts["legacy_camera_status"] = run([tools["vcgencmd"], "get_camera"])
if shutil.which("systemctl"):
    service_result = run(["systemctl", "list-units", "--type=service", "--state=running",
                          "--no-pager", "--no-legend"])
    facts["related_running_services"] = [
        line for line in service_result.get("stdout", "").splitlines()
        if any(word in line.lower() for word in ("camera", "motion", "mjpg", "stream", "robot"))]

still_tool = next((tools[name] for name in ("rpicam-still", "libcamera-still", "raspistill")
                   if tools[name]), None)
if still_tool:
    # No preview window, GPIO commands, service changes, installs, or persistent remote image.
    with tempfile.TemporaryDirectory(prefix="garage-camera-probe-") as directory:
        destination = Path(directory) / "probe.jpg"
        capture = run([still_tool, "--nopreview", "--timeout", "1500", "--width", "640",
                       "--height", "480", "--output", str(destination)], timeout=25)
        facts["photo_capture"] = capture
        if capture.get("exit_code") == 0 and destination.is_file():
            data = destination.read_bytes()
            if data.startswith(b"\xff\xd8") and len(data) <= 2_000_000:
                facts["photo_jpeg_base64"] = base64.b64encode(data).decode("ascii")
else:
    facts["photo_capture"] = {"status": "No supported still-photo command installed"}
print(json.dumps(facts, indent=2))
