"""Inspect available capture libraries and existing sudo access; no configuration edits."""
import glob
import importlib.util
import json
import os
from pathlib import Path
import subprocess

result = {"python_modules": {name: importlib.util.find_spec(name) is not None
                             for name in ("cv2", "PIL", "numpy")},
          "video_names": {path: Path(path).read_text().strip()
                          for path in glob.glob('/sys/class/video4linux/*/name')},
          "sudo_without_prompt": False}
p = subprocess.run(["sudo", "-n", "true"], capture_output=True, text=True)
result["sudo_without_prompt"] = p.returncode == 0
result["sudo_message"] = p.stderr.strip()
if p.returncode == 0:
    code = r'''
import os,fcntl,json,struct
result={}
fd=os.open('/dev/video0',os.O_RDWR|os.O_NONBLOCK)
try:
 b=bytearray(104)
 fcntl.ioctl(fd,0x80685600,b,True)
 result['driver']=bytes(b[0:16]).split(b'\0')[0].decode('utf-8','replace')
 result['card']=bytes(b[16:48]).split(b'\0')[0].decode('utf-8','replace')
 result['capabilities']=hex(struct.unpack_from('I',b,84)[0])
 result['device_caps']=hex(struct.unpack_from('I',b,88)[0])
 formats=[]
 for index in range(20):
  b=bytearray(64)
  struct.pack_into('II',b,0,index,1)
  try:fcntl.ioctl(fd,0xc0405602,b,True)
  except OSError:break
  formats.append({'description':bytes(b[12:44]).split(b'\0')[0].decode('utf-8','replace'),'fourcc':bytes(b[44:48]).decode('ascii','replace')})
 result['formats']=formats
finally:os.close(fd)
print(json.dumps(result))
'''
    p = subprocess.run(["sudo", "-n", "python3", "-c", code], capture_output=True, text=True, timeout=15)
    result['device_query_exit'] = p.returncode
    result['device_query_stderr'] = p.stderr
    if p.returncode == 0:
        result['device_query'] = json.loads(p.stdout)
print(json.dumps(result, indent=2))
