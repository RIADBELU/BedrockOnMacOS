"""Send the Xbox Live events Minecraft recorded to Xbox Live, for achievements.

Minecraft's achievements are event based: the game reports gameplay
(BlockBroken, ItemAcquired, AwardAchievement, ...) and Xbox Live grades
achievements from those reports. On Windows, Gaming Services uploads what the
game passes to XGameEventWrite; here the GDK runtime records each call
(patches/gdk/0006) and this module uploads exactly those records, once each,
for the signed-in account. It never creates, edits, merges or replays an
event, and only runs for an online session whose profile opted in. Event
tickets are minted for the selected Xbox account independently of Store sign-in.

Wire format, by source (docs/achievements.md):
- Microsoft's Xbox Live SDK (xbox-live-api, MIT), events_service_xsapi /
  event.cpp / event_upload_payload.cpp: collector URL, instrumentation key
  P-XBL-T<titleId>, event name Microsoft.XboxLive.T<titleId>.<name>, the
  Microsoft.XboxLive.InGame base data, a device ticket for the vortex endpoint
  and a user ticket for the events endpoint.
- Microsoft's 1DS SDK (cpp_client_telemetry, Apache-2.0): the device ticket in
  an AuthXToken header and user tickets as "<id>"="x:XBL3.0 x=<uhs>;<token>".
- BedrockOnLinux's uploader (bol/gameevents.py, MIT): the CLL Common Schema
  2.1 envelope and X-prefixed headers XSAPI's closed CLL library writes. This
  is the one part no Microsoft source confirms; it lives in envelope() and
  headers() alone so a Windows capture can correct it.
"""
import json
import os
from pathlib import Path
import random
import re
import threading
import time
import urllib.error
import urllib.request

COLLECTOR = 'https://vortex.data.microsoft.com/collect/v1'
# Title endpoints: *.data.microsoft.com -> http://vortex.microsoft.com (the
# device ticket XSAPI asks for at vortex-win.data.microsoft.com) and
# vortex-events.xboxlive.com -> http://events.xboxlive.com (the user ticket).
DEVICE_RELYING_PARTY = 'http://vortex.microsoft.com'
USER_RELYING_PARTY = 'http://events.xboxlive.com'
TITLE_ID = 896928775
MAX_BATCH = 50
FLUSH_SECONDS = 5
RETRY_SECONDS = 15
TIMEOUT_SECONDS = 20
FINAL_ATTEMPTS = 3
TICKET_MARGIN = 300
RECORD_LIMIT = 4 * 65536 + 4096
_NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,127}\Z')
ACHIEVEMENTS = 'https://achievements.xboxlive.com/users/xuid(%s)/achievements?titleId=%d&maxItems=500&unlockedOnly=true'
MARKER = 'BOM_ACHIEVEMENT_UNLOCKED '
# Xbox grants an event-based achievement a few seconds after the events arrive.
CHECK_DELAYS = (4, 10, 25)
ICON_HOSTS = ('.xboxlive.com', '.xbox.com')
ICON_LIMIT = 2 * 1024 * 1024


def state_path(session):
    return Path(str(session) + '.upload.json')


def load_state(session):
    try:
        value = json.loads(state_path(session).read_text())
        if isinstance(value, dict) and isinstance(value.get('offset'), int) and value['offset'] >= 0:
            return value
    except (OSError, ValueError):
        pass
    return {'offset': 0, 'sent': 0, 'refused': 0, 'awarded': 0}


def save_state(session, state):
    path = state_path(session)
    temporary = path.with_name(path.name + '.tmp')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump(state, stream)
    os.replace(temporary, path)


def mark_eligible(session):
    """Only a session marked at launch (Windows title, opted in) is ever sent."""
    save_state(session, {**load_state(session), 'eligible': True, 'epoch': random.getrandbits(62)})


def pending(session, offset):
    """Complete records after offset as (end_offset, record); a partial line waits."""
    try:
        with open(session, 'rb') as stream:
            stream.seek(offset)
            data = stream.read()
    except OSError:
        return []
    records, position = [], offset
    for line in data.split(b'\n')[:-1]:
        position += len(line) + 1
        if not line.strip() or len(line) > RECORD_LIMIT:
            records.append((position, None))
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        records.append((position, record))
    return records


def base_data(record):
    """XSAPI's Microsoft.XboxLive.InGame base data, from one recorded call, or None."""
    if not isinstance(record, dict) or record.get('version') != 1:
        return None
    name, scid, xuid = record.get('name'), record.get('scid'), record.get('xuid')
    if not (isinstance(name, str) and _NAME.match(name) and isinstance(scid, str) and scid
            and isinstance(xuid, str) and xuid.isdigit() and xuid != '0'):
        return None
    try:
        # The game serialized both bags itself; XSAPI embeds their values as JSON.
        dimensions = json.loads(record.get('dimensions') or '{}')
        measurements = json.loads(record.get('measurements') or '{}')
    except (ValueError, TypeError):
        return None
    if not isinstance(dimensions, dict) or not isinstance(measurements, dict):
        return None
    return {'name': name, 'serviceConfigId': scid, 'playerSessionId': str(record.get('playSessionId') or ''),
            'titleId': str(TITLE_ID), 'userId': xuid, 'properties': dimensions, 'measurements': measurements}


def envelope(record, base, sequence, epoch):
    """One CLL Common Schema 2.1 line (reconstructed; see module docstring)."""
    stamp = record.get('time') if isinstance(record.get('time'), str) else None
    return {
        'ver': '2.1', 'name': 'Microsoft.XboxLive.T%d.%s' % (TITLE_ID, base['name']),
        'time': stamp or time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime()),
        'popSample': 100.0, 'epoch': str(epoch), 'seqNum': sequence, 'iKey': 'P-XBL-T%d' % TITLE_ID,
        'flags': 257, 'os': 'Windows', 'osVer': '10.0',
        'ext': {'user': {'localId': ''}, 'device': {'localId': '', 'deviceClass': 'Windows.Desktop'},
                'android': {'ver': '1.0', 'libVer': '3.170921.0', 'tickets': [base['userId']]}},
        'data': {'baseType': 'Microsoft.XboxLive.InGame', 'baseData': base},
    }


def headers(device, user, xuid, now=None):
    """Collector headers; device and user are (uhs, token). Contains secrets."""
    return {
        'Content-Type': 'application/x-json-stream; charset=utf-8',
        'Accept': 'application/json',
        'X-UploadTime': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(now)),
        'X-AuthXToken': 'XBL3.0 x=%s;%s' % device,
        'X-Tickets': '"%s"="x:XBL3.0 x=%s;%s"' % ((xuid,) + tuple(user)),
    }


def post(body, request_headers):
    request = urllib.request.Request(COLLECTOR, data=body, headers=request_headers, method='POST')
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.read(65536).decode('utf-8', 'replace')
    except urllib.error.HTTPError as error:
        return error.code, ''
    except (OSError, ValueError):
        return None, ''


def fetch_unlocked(xuid, auth):
    """The account's unlocked Minecraft for Windows achievements, read as the game does."""
    uhs, token = auth()
    request = urllib.request.Request(ACHIEVEMENTS % (xuid, TITLE_ID), headers={
        'Authorization': 'XBL3.0 x=%s;%s' % (uhs, token), 'x-xbl-contract-version': '2',
        'Accept': 'application/json', 'Accept-Language': 'en-US'})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        data = json.loads(response.read(4 * 1024 * 1024))
    return data.get('achievements', []) if isinstance(data, dict) else []


def _unlock_time(achievement):
    from datetime import datetime, timezone
    raw = ((achievement.get('progression') or {}).get('timeUnlocked') or '').rstrip('Z')
    try:
        stamp = datetime.fromisoformat(raw[:26])
    except ValueError:
        return None
    return stamp.replace(tzinfo=timezone.utc).timestamp()


class UnlockWatcher:
    """Announce achievements Xbox grants during this session, each once.

    Only achievements unlocked since the session started count, so a slow
    check never announces an old one. The launcher shows each marker line as
    an "Achievement unlocked" card over the game.
    """

    def __init__(self, xuid, auth, icons, *, started=None, fetch=fetch_unlocked, download=None,
                 emit=print, sleep=time.sleep, clock=time.time):
        self.xuid, self.auth, self.icons = xuid, auth, Path(icons) if icons else None
        self.started = (clock() if started is None else started) - 60
        self._fetch, self._download = fetch, download or self.download_icon
        self.emit, self._sleep = emit, sleep
        self.announced = set()
        self._lock = threading.Lock()

    def check(self):
        try:
            achievements = self._fetch(self.xuid, self.auth)
        except Exception:
            return 0
        found = 0
        for achievement in achievements:
            if not isinstance(achievement, dict) or achievement.get('progressState') != 'Achieved':
                continue
            identifier, when = str(achievement.get('id')), _unlock_time(achievement)
            with self._lock:
                if identifier in self.announced or when is None or when < self.started:
                    continue
                self.announced.add(identifier)
            found += 1
            self.announce(achievement)
        return found

    def announce(self, achievement):
        score = next((r.get('value') for r in achievement.get('rewards') or []
                      if isinstance(r, dict) and r.get('type') == 'Gamerscore'), None)
        icon = next((a.get('url') for a in achievement.get('mediaAssets') or []
                     if isinstance(a, dict) and a.get('type') == 'Icon'), None)
        path = self._download(str(achievement.get('id')), icon) if icon else None
        name = str(achievement.get('name') or 'Achievement')[:120]
        self.emit(MARKER + json.dumps({'id': str(achievement.get('id')), 'name': name,
                                       'description': str(achievement.get('description') or '')[:240],
                                       'gamerscore': int(score) if str(score or '').isdigit() else None,
                                       'icon': str(path) if path else None}))
        self.emit('Xbox achievements: unlocked "%s"%s.' % (name, ' (%s gamerscore)' % score if score else ''))

    def download_icon(self, identifier, url):
        from urllib.parse import urlparse
        if self.icons is None or not re.fullmatch(r'[0-9]{1,8}', identifier):
            return None
        parsed = urlparse(url)
        if parsed.scheme != 'https' or not (parsed.hostname or '').endswith(ICON_HOSTS):
            return None
        target = self.icons / ('%d-%s.png' % (TITLE_ID, identifier))
        if target.is_file() and not target.is_symlink():
            return target
        try:
            self.icons.mkdir(mode=0o700, parents=True, exist_ok=True)
            with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
                data = response.read(ICON_LIMIT + 1)
            if len(data) > ICON_LIMIT:
                return None
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(data)
            return target
        except OSError:
            return None

    def after_upload(self, wait=False):
        """Look a few times over the next half minute; Xbox grants asynchronously."""
        def run():
            last = 0
            for delay in CHECK_DELAYS:
                self._sleep(delay - last)
                last = delay
                if self.check():
                    return
        if wait:
            run()
        else:
            threading.Thread(target=run, name='xbox-unlocks', daemon=True).start()


class Uploader:
    """Upload one session's recorded events while the game runs, then finish."""

    def __init__(self, session, tickets, *, send=post, clock=time.time,
                 emit=print, dry_run=False, unlocks=None, expected_xuid=None):
        self.session = Path(session)
        self._tickets = tickets          # () -> {'device': (uhs, token, expiry), 'user': (...)}
        self._send, self._clock, self.emit = send, clock, emit
        self.dry_run = dry_run
        self.expected_xuid = expected_xuid
        self._cached = None
        self._stop = threading.Event()
        self._thread = None
        self.state = load_state(self.session)
        self.failures = 0
        self.unlocks = unlocks          # UnlockWatcher, or None
        self._sent_since_check = False

    @property
    def eligible(self):
        return self.state.get('eligible') is True

    def tickets(self):
        now = self._clock()
        cached = self._cached
        if cached and all(cached[name][2] - TICKET_MARGIN > now for name in ('device', 'user')):
            return cached
        self._cached = self._tickets()
        return self._cached

    def flush(self):
        """Send what is pending, in order. True when nothing is left to send."""
        if not self.eligible:
            return True
        while True:
            batch = pending(self.session, self.state['offset'])[:MAX_BATCH]
            if not batch:
                return True
            lines, users, awarded = [], set(), 0
            sequence = self.state.get('seq', 0)
            for _, record in batch:
                base = base_data(record)
                if base is None:
                    continue  # malformed record: skipped, never repaired
                sequence += 1
                lines.append(json.dumps(envelope(record, base, sequence, self.state.get('epoch', 0)),
                                        separators=(',', ':')))
                users.add(base['userId'])
                awarded += base['name'] == 'AwardAchievement'
            end = batch[-1][0]
            if not lines:
                self.state['offset'] = end
                save_state(self.session, self.state)
                continue
            if len(users) != 1:
                # A ticket vouches for its own user only; never send anyone else's events.
                self.state['offset'] = end
                save_state(self.session, self.state)
                continue
            if self.expected_xuid is not None and users != {self.expected_xuid}:
                return False
            if self.dry_run:
                self.emit('Xbox achievements (dry run): would send %d events (%d achievement reports).'
                          % (len(lines), awarded))
                self.state.update(offset=end, seq=sequence)
                return True
            try:
                tickets = self.tickets()
            except Exception:
                return False
            device, user = tickets['device'][:2], tickets['user'][:2]
            status, answer = self._send(('\n'.join(lines) + '\n').encode(),
                                        headers(device, user, next(iter(users)), self._clock()))
            if status in (401, 403):
                self._cached = None
                return False
            if status != 200:
                return False
            accepted, refused = len(lines), 0
            try:
                value = json.loads(answer)
                accepted, refused = int(value.get('acc', accepted)), int(value.get('rej', 0))
            except (ValueError, TypeError, AttributeError):
                pass
            self.state.update(offset=end, seq=sequence, sent=self.state.get('sent', 0) + accepted,
                              refused=self.state.get('refused', 0) + refused,
                              awarded=self.state.get('awarded', 0) + awarded)
            save_state(self.session, self.state)
            if accepted and self.unlocks is not None:
                self._sent_since_check = True

    def _run(self):
        delay = FLUSH_SECONDS
        while not self._stop.wait(delay):
            try:
                delay = FLUSH_SECONDS if self.flush() else RETRY_SECONDS
            except Exception:
                delay = RETRY_SECONDS
            if self._sent_since_check:
                self._sent_since_check = False
                self.unlocks.after_upload()

    def start(self):
        if self.eligible and self._thread is None:
            self._thread = threading.Thread(target=self._run, name='xbox-events', daemon=True)
            self._thread.start()
        return self

    def stop(self):
        """Last events arrive at quit: send them, briefly, then report."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=TIMEOUT_SECONDS + 5)
        for _ in range(FINAL_ATTEMPTS):
            try:
                if self.flush():
                    break
            except Exception:
                pass
            time.sleep(1)
        self.report()
        if self._sent_since_check:
            # The game hands most events over at quit; look once more before Play ends.
            self._sent_since_check = False
            self.emit('Xbox achievements: checking Xbox for new achievements…')
            self.unlocks.after_upload(wait=True)

    def report(self):
        if not self.eligible:
            return
        left = len([1 for _, record in pending(self.session, self.state['offset']) if base_data(record)])
        parts = ['%d Xbox game event%s sent' % (self.state.get('sent', 0), '' if self.state.get('sent') == 1 else 's')]
        if self.state.get('awarded'):
            parts.append('%d achievement report%s' % (self.state['awarded'], '' if self.state['awarded'] == 1 else 's'))
        if self.state.get('refused'):
            parts.append('%d refused by Xbox Live' % self.state['refused'])
        if left:
            parts.append('%d not sent yet' % left)
        self.emit('Xbox achievements: ' + ', '.join(parts) + '.')
