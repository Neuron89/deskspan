"""Optional rotation: a per-user scheduled task that runs "DeskSpan --rotate" every N minutes.

The task starts a windowless program (the packaged exe, or pythonw when running from
source), so nothing flashes on screen. It needs no admin rights and only runs while
the user is logged on. All monitors switch in the same run.
"""
import datetime
import os
import re
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape

TASK_NAME = "DeskSpan rotation"
_NO_WINDOW = 0x08000000


def rotate_command():
    """(program, arguments) that performs one rotation without a console window."""
    if getattr(sys, "frozen", False):
        return sys.executable, "--rotate"
    exe_dir = os.path.dirname(sys.executable)
    pythonw = os.path.join(exe_dir, "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = sys.executable
    launcher = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "DeskSpan.pyw")
    return pythonw, '"%s" --rotate' % launcher


def task_xml(minutes, program, arguments, start=None):
    minutes = max(1, int(minutes))
    start = start or (datetime.datetime.now() + datetime.timedelta(minutes=minutes))
    return """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Switches to the next DeskSpan wallpaper set on every monitor.</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition>
        <Interval>PT%dM</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>%s</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>false</StartWhenAvailable>
    <ExecutionTimeLimit>PT5M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>%s</Command>
      <Arguments>%s</Arguments>
    </Exec>
  </Actions>
</Task>
""" % (minutes, start.strftime("%Y-%m-%dT%H:%M:%S"), escape(program), escape(arguments))


def _schtasks(*args):
    return subprocess.run(["schtasks.exe", *args], capture_output=True, text=True, creationflags=_NO_WINDOW)


def enable(minutes):
    """Create or replace the rotation task. Raises RuntimeError with schtasks' message on failure."""
    program, arguments = rotate_command()
    fd, path = tempfile.mkstemp(suffix=".xml", prefix="deskspan-task-")
    try:
        with os.fdopen(fd, "w", encoding="utf-16") as f:
            f.write(task_xml(minutes, program, arguments))
        r = _schtasks("/Create", "/TN", TASK_NAME, "/XML", path, "/F")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "schtasks failed").strip())


def disable():
    r = _schtasks("/Delete", "/TN", TASK_NAME, "/F")
    return r.returncode == 0


def interval_minutes():
    """Minutes between rotations if the task exists, else None."""
    r = _schtasks("/Query", "/TN", TASK_NAME, "/XML")
    if r.returncode != 0:
        return None
    m = re.search(r"<Interval>PT(?:(\d+)H)?(?:(\d+)M)?</Interval>", r.stdout or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
