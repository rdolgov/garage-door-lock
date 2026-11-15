"""Pause only the isolated replay child while a Pi cools; never the live service."""
import argparse
import json
import math
from pathlib import Path
import signal
import subprocess
import time


class ThermalGate:
    def __init__(self, limit=85., resume=82., maximum_pause=300.):
        if not 50 <= resume < limit <= 85 or maximum_pause <= 0:
            raise ValueError('Invalid thermal guard limits.')
        self.limit, self.resume, self.maximum_pause = limit, resume, maximum_pause
        self.paused_at = None

    def observe(self, temperature, now):
        if not math.isfinite(temperature) or not 0 < temperature < 130:
            raise ValueError('Invalid temperature sensor reading.')
        if self.paused_at is not None:
            if temperature <= self.resume:
                self.paused_at = None
                return 'resume'
            if now-self.paused_at >= self.maximum_pause:
                raise RuntimeError('Pi did not cool within the bounded replay pause.')
        elif temperature >= self.limit:
            self.paused_at = now
            return 'pause'
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--sensor',type=Path,default=Path('/sys/class/thermal/thermal_zone0/temp'))
    parser.add_argument('command',nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:parser.error('A replay command is required.')
    gate = ThermalGate()
    evidence = {'limit_c':gate.limit,'resume_c':gate.resume,'events':[],'all_checks_passed':False}
    child = None
    def interrupted(number, frame):
        raise RuntimeError('Thermal replay interrupted by signal '+str(number))
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, interrupted)
    def save():
        temporary = args.report.with_suffix('.thermal-next.json')
        temporary.write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        temporary.replace(args.report)
    try:
        # Check the sensor before starting a separate process.
        initial = int(args.sensor.read_text())/1000
        if not math.isfinite(initial) or not 0 < initial < 130:raise ValueError('Invalid initial sensor reading.')
        child = subprocess.Popen(command)
        evidence.update(child_pid=child.pid,initial_temperature_c=initial)
        save()
        started = time.monotonic()
        while child.poll() is None:
            temperature = int(args.sensor.read_text())/1000
            evidence['maximum_temperature_c'] = max(temperature,evidence.get('maximum_temperature_c',temperature))
            action = gate.observe(temperature,time.monotonic())
            if action:
                child.send_signal(signal.SIGSTOP if action == 'pause' else signal.SIGCONT)
                evidence['events'].append({'action':action,'temperature_c':temperature,'elapsed_seconds':time.monotonic()-started})
                save()
            if time.monotonic()-started > 1200:raise RuntimeError('Bounded thermal replay duration exceeded.')
            time.sleep(.25)
        evidence.update(child_exit_code=child.returncode,all_checks_passed=child.returncode==0)
        if child.returncode:raise RuntimeError('Isolated replay failed with exit code '+str(child.returncode))
    except BaseException as exc:
        evidence['error'] = str(exc)
        raise
    finally:
        if child is not None and child.poll() is None:
            child.send_signal(signal.SIGCONT)
            child.terminate()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill();child.wait(timeout=5)
        save()


if __name__ == '__main__':main()
