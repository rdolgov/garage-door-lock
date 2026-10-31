"""Exercise spoken collection transitions and mute on the authorized LAN Pi."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

BASE = 'http://pi3-robot.local:8080'
REPORT = Path(__file__).resolve().parent.parent/'review'/'spoken-status-live.json'


def get():
    with urlopen(BASE+'/api/status', timeout=10) as response:
        return json.load(response)


def post(path, body):
    request = Request(BASE+path, data=json.dumps(body).encode(), method='POST',
                      headers={'Content-Type': 'application/json', 'Origin': BASE,
                               'X-CSRF-Token': get()['csrf_token']})
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def wait_for(predicate, message, seconds=25):
    deadline = time.monotonic()+seconds
    while time.monotonic() < deadline:
        state = get()
        if predicate(state):
            return state
        if state.get('announcements', {}).get('error'):
            raise AssertionError(state['announcements']['error'])
        time.sleep(.25)
    raise AssertionError(message)


def main():
    initial = get()
    assert not initial['capture']['running'], 'Live smoke test expects paused collection'
    assert initial['announcements']['enabled'] and initial['announcements']['available']
    settings = initial['settings']
    report = {'url': BASE, 'checks': {}, 'initial_images': initial['capture']['total_images']}
    try:
        wait_for(lambda s: not s['announcements']['busy'], 'Startup speech did not settle')
        started_at = get()['announcements']['last_spoken_at']
        post('/api/start', {})
        started = wait_for(lambda s: s['announcements']['last_message'] == 'Image collection started.'
                           and s['announcements']['last_spoken_at'] != started_at,
                           'Start was not spoken')
        report['checks']['real_start_spoken'] = started['capture']['running']
        start = time.monotonic()
        post('/api/stop', {})
        report['stop_request_seconds'] = round(time.monotonic()-start, 3)
        stopped = wait_for(lambda s: s['announcements']['last_message'] == 'Image collection stopped.'
                           and not s['announcements']['busy'], 'Stop was not spoken')
        report['checks']['real_stop_spoken'] = not stopped['capture']['running']
        report['checks']['stop_control_responsive'] = report['stop_request_seconds'] < 2
        muted = post('/api/audio/settings', {'enabled': False})
        report['checks']['mute_applied'] = not muted['announcements']['enabled']
        previous_spoken = muted['announcements']['last_spoken_at']
        post('/api/start', {'mode': 'interval', 'interval_seconds': 1})
        time.sleep(3.5)
        muted_capture = post('/api/stop', {})
        report['checks']['muted_collection_saves_without_speech'] = (
            muted_capture['capture']['total_images'] > muted['capture']['total_images']
            and muted_capture['announcements']['last_spoken_at'] == previous_spoken)
    finally:
        post('/api/stop', {})
        post('/api/settings', settings)
        post('/api/audio/settings', {'enabled': True})
    final = wait_for(lambda s: s['announcements']['last_message'] == 'Image collection is paused.'
                     and not s['announcements']['busy'], 'Final paused state was not spoken')
    final.pop('csrf_token', None)
    report['checks']['final_paused_live_and_voice_enabled'] = (
        not final['capture']['running'] and final['camera']['connected']
        and final['announcements']['enabled'] and final['announcements']['error'] is None)
    report['checks']['settings_restored'] = final['settings'] == settings
    report['final_status'] = final
    report['checked_at_utc'] = datetime.now(timezone.utc).isoformat()
    report['all_checks_passed'] = all(report['checks'].values())
    REPORT.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'all_checks_passed': report['all_checks_passed'],
                      'checks': report['checks'], 'stop_request_seconds': report['stop_request_seconds'],
                      'final_images': final['capture']['total_images']}), flush=True)
    assert report['all_checks_passed'], report['checks']


if __name__ == '__main__':
    main()
