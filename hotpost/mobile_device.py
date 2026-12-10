"""Explicit Android control through an existing WireGuard route, or a phone on another PC's USB
reached through an SSH-tunnelled adb server (docs/PHONE_REMOTE_USB.md), never a web API."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import xml.etree.ElementTree as ET


class MobileError(ValueError):
    pass


def run(args, *, input=None, timeout=30):
    result = subprocess.run([str(a) for a in args], input=input, capture_output=True,
                            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    if result.returncode:
        raise MobileError('장치 명령이 실패했습니다: '+result.stderr.decode('utf8', 'replace')[-600:])
    return result.stdout


WIREGUARD = 'wireguard'
REMOTE_USB = 'remote_usb'  # phone on another PC's USB, reached through an SSH-forwarded adb server
TUNNEL_HOST = '127.0.0.1'
DEFAULT_TUNNEL_PORT = 5038
WIREGUARD_KEYS = ('phone_ip', 'adb_port', 'vpn_network', 'android_serial')
TUNNEL_CLOSED = 'B PC 로 가는 연결(터널)이 꺼져 있어요. 작업실의 start-phone-tunnel.cmd 를 먼저 켜 주세요.'


@dataclass
class DeviceConfig:
    phone_ip: str = ''
    adb_port: int = 0
    vpn_network: str = '10.9.0.0/24'
    android_serial: str = ''
    transport: str = WIREGUARD
    adb_server_port: int = DEFAULT_TUNNEL_PORT

    @property
    def remote_usb(self):
        return self.transport == REMOTE_USB

    def validate(self):
        if self.transport == REMOTE_USB:
            if not isinstance(self.android_serial, str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', self.android_serial):
                raise MobileError('원격 USB 방식에는 B PC 에 꽂은 폰의 USB 일련번호(--serial)가 필요해요.')
            # 5037 is this PC's own adb server (the WireGuard phone); never reuse it for the tunnel.
            if type(self.adb_server_port) is not int or not 1024 <= self.adb_server_port <= 65535 or self.adb_server_port == 5037:
                raise MobileError('터널 포트는 1024~65535 사이에서 5037 이 아닌 번호여야 해요(기본 5038).')
            return self
        if self.transport != WIREGUARD:
            raise MobileError('연결 방식은 wireguard 또는 remote_usb 만 쓸 수 있어요.')
        if not self.phone_ip or not self.adb_port:
            raise MobileError('휴대폰의 WireGuard IP와 ADB 연결 포트가 필요합니다.')
        try:
            ip = ipaddress.ip_address(self.phone_ip)
            network = ipaddress.ip_network(self.vpn_network)
        except ValueError as exc:
            raise MobileError('IP와 WireGuard 대역을 확인하세요.') from exc
        if (ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified
                or not network.is_private or ip not in network or type(self.adb_port) is not int
                or not 1 <= self.adb_port <= 65535):
            raise MobileError('WireGuard 사설 대역 안의 휴대폰 IP와 올바른 포트가 필요합니다.')
        return self

    @property
    def endpoint(self):
        self.validate()
        if self.remote_usb:
            # Callers that would hand an IP:port to adb/u2 must use adb_args()/ui_device() instead.
            raise MobileError('원격 USB 방식은 IP 주소로 연결하지 않아요. adb_args()/ui_device()를 쓰세요.')
        return f'{self.phone_ip}:{self.adb_port}'

    @property
    def label(self):
        self.validate()
        if self.remote_usb:
            return f'usb:{self.android_serial}@{TUNNEL_HOST}:{self.adb_server_port}'
        return self.endpoint

    def as_dict(self):
        """Saved form. The WireGuard file keeps exactly its original four keys."""
        if self.remote_usb:
            return {'transport': REMOTE_USB, 'android_serial': self.android_serial,
                    'adb_server_port': self.adb_server_port}
        return {k: getattr(self, k) for k in WIREGUARD_KEYS}

    @classmethod
    def load(cls, path):
        path = Path(path)
        return cls(**json.loads(path.read_text('utf8'))) if path.exists() else cls()

    def save(self, path):
        self.validate()
        atomic_json(Path(path), self.as_dict())


def adb_args(config):
    """adb arguments (after the executable) that reach exactly this phone and its adb server."""
    config.validate()
    if config.remote_usb:
        return ['-H', TUNNEL_HOST, '-P', str(config.adb_server_port), '-s', config.android_serial]
    return ['-s', config.endpoint]


def ui_device(config):
    """uiautomator2 device for this config. u2 talks to its on-phone server through the
    adb server's own transport (no local `adb forward` port), so a tunnelled server works.
    The tunnel client is passed explicitly; global adbutils/env settings stay untouched."""
    import uiautomator2 as u2
    if not config.validate().remote_usb:
        return u2.connect(config.endpoint)
    from adbutils import AdbClient
    if not tunnel_open(config.adb_server_port):
        raise MobileError(TUNNEL_CLOSED)
    return u2.connect(AdbClient(host=TUNNEL_HOST, port=config.adb_server_port).device(config.android_serial))


def tunnel_open(port):
    try:
        with socket.create_connection((TUNNEL_HOST, port), timeout=3):
            return True
    except OSError:
        return False


def parse_devices(text):
    """`adb devices` output -> {serial: state}."""
    states = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and not line.startswith(('List of devices', '*')):
            states[parts[0]] = parts[1]
    return states


def same_phone(a, b):
    if a.android_serial and a.android_serial == b.android_serial:
        return True
    return not a.remote_usb and not b.remote_usb and a.phone_ip == b.phone_ip


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), 'utf8')
    os.replace(temporary, path)


def device_name(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', value):
        raise MobileError('기기 이름은 영문 소문자로 시작하는 영문·숫자·밑줄·하이픈 32자 이내입니다.')
    if value.upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:
        raise MobileError('이 기기 이름은 Windows에서 사용할 수 없습니다.')
    return value


class DeviceRegistry:
    """Named phones preserve the original primary config and pairing keys in place."""
    def __init__(self, data_dir):
        self.root = Path(data_dir).resolve()
        self.folder = self.root / 'mobile-devices'

    def path(self, name):
        name = device_name(name)
        return self.root / '.mobile-device.json' if name == 'primary' else self.folder / (name+'.json')

    def devices(self):
        names = {'primary'} if self.path('primary').is_file() else set()
        if self.folder.is_dir():
            names.update(p.stem for p in self.folder.glob('*.json'))
        rows = []
        for name in sorted(names):
            config = DeviceConfig.load(self.path(name)).validate()
            rows.append({'device_id': device_name(name), 'config_file': str(self.path(name)),
                         **config.as_dict(), 'transport': config.transport})
        return rows

    def save(self, name, config):
        config.validate()
        with phone_lock(self.folder):
            for row in self.devices():
                other = DeviceConfig.load(row['config_file'])
                # WireGuard phones compare IP or serial as before; USB phones compare the USB serial.
                if row['device_id'] != name and same_phone(config, other):
                    raise MobileError('같은 휴대폰이 다른 기기 이름으로 이미 등록되어 있습니다.')
            config.save(self.path(name))

    def lock_folder(self, name):
        name = device_name(name)
        root = self.root / 'mobile-reels'
        return root if name == 'primary' else root / 'device-locks' / name


@contextmanager
def phone_lock(folder):
    """Kernel lock, released after process death; only one phone action at a time."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder/'phone.lock').open('a+b') as stream:
        stream.seek(0); stream.write(b'0'); stream.flush(); stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise MobileError('다른 휴대폰 작업이 진행 중입니다.') from exc
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def wireguard_route(ip):
    if os.name != 'nt':
        raise MobileError('이 PC용 경로 검증은 Windows WireGuard 인터페이스를 사용합니다.')
    # ip has already been parsed as IPv4, not interpolated user shell syntax.
    ip = str(ipaddress.IPv4Address(ip))
    script = ('[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new(); '
              f'$r=Find-NetRoute -RemoteIPAddress {ip} -ErrorAction Stop; '
              '$a=Get-NetAdapter -InterfaceIndex ($r | Select-Object -Last 1).InterfaceIndex -ErrorAction Stop; '
              '$a | Select-Object Name,InterfaceDescription,Status | ConvertTo-Json -Compress')
    value = json.loads(run(['powershell.exe', '-NoProfile', '-Command', script]).decode('utf8', 'replace').lstrip('\ufeff'))
    if 'wireguard' not in value.get('InterfaceDescription', '').lower() or value.get('Status') != 'Up':
        raise MobileError('휴대폰 IP로 가는 활성 WireGuard 경로가 확인되지 않습니다.')
    return value


def phone_answers(ip, attempts=2):
    """ICMP reachability of the phone over the VPN; used only to explain an ADB port failure."""
    ip = str(ipaddress.IPv4Address(ip))
    flag = '-n' if os.name == 'nt' else '-c'
    wait = ['-w', '1500'] if os.name == 'nt' else ['-W', '2']
    for _ in range(attempts):
        try:
            result = subprocess.run(['ping', flag, '1', *wait, ip], capture_output=True, timeout=6,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        except (OSError, subprocess.TimeoutExpired):
            continue
        # Windows ping returns 0 for "Destination host unreachable" too; require a TTL reply.
        if result.returncode == 0 and b'TTL=' in result.stdout.upper():
            return True
    return False


class AdbDevice:
    def __init__(self, config, executable=None):
        self.config = config.validate()
        if executable is None:
            from adbutils import adb_path
            executable = adb_path()
        self.executable = executable

    def command(self, *args, device=True, **kwargs):
        if self.config.remote_usb:
            # Every call goes to the tunnelled adb server, never this PC's default 5037 server.
            server = adb_args(self.config)
            prefix = [self.executable] + (server if device else server[:4])
        else:
            prefix = [self.executable] + (['-s', self.config.endpoint] if device else [])
        return run(prefix+list(args), **kwargs)

    def preflight(self):
        if self.config.remote_usb:
            if not tunnel_open(self.config.adb_server_port):
                raise MobileError(TUNNEL_CLOSED)
            return {'transport': REMOTE_USB, 'tunnel': f'{TUNNEL_HOST}:{self.config.adb_server_port}'}
        route = wireguard_route(self.config.phone_ip)
        try:
            with socket.create_connection((self.config.phone_ip, self.config.adb_port), timeout=4):
                pass
        except OSError as exc:
            # 포트 문제와 휴대폰 VPN 끊김을 구분해 사용자에게 필요한 조작만 정확히 요청한다(2026-11-24).
            if not phone_answers(self.config.phone_ip):
                raise MobileError(
                    f'휴대폰({self.config.phone_ip})이 VPN에서 응답하지 않습니다. 포트 문제가 아닙니다. '
                    '휴대폰의 Wi-Fi·WireGuard 터널이 켜져 있는지, 화면 잠금이 풀려 있는지 확인하세요.') from exc
            raise MobileError(
                f'휴대폰은 VPN에서 응답하지만 연결 포트 {self.config.adb_port}이 닫혀 있습니다. '
                '무선 디버깅을 켜고 "IP 주소 및 포트"의 콜론 뒤 새 포트를 알려 주세요.') from exc
        return route

    def pair(self, port, code):
        self.refuse_pair_for_usb()
        self.preflight_pair(port)
        if not re.fullmatch(r'\d{6}', code):
            raise MobileError('휴대폰에 표시된 일회용 6자리 페어링 코드가 필요합니다.')
        # Code goes to stdin, never command line, config, or receipt.
        try:
            answer = self.command('pair', f'{self.config.phone_ip}:{int(port)}', device=False,
                                  input=(code+'\n').encode(), timeout=30)
        except (MobileError, subprocess.TimeoutExpired) as exc:
            raise MobileError('ADB 페어링이 완료되지 않았습니다. 폰의 현재 코드/페어링 포트를 확인하세요.') from exc
        if b'Successfully paired' not in answer:
            raise MobileError('ADB 페어링 성공 응답이 없습니다.')
        return {'paired': True}

    def refuse_pair_for_usb(self):
        if self.config.remote_usb:
            raise MobileError("원격 USB 방식은 페어링이 필요 없어요. 폰을 B PC 에 USB 로 꽂고, 폰 화면에 뜨는 "
                              "'USB 디버깅 허용'만 눌러 주세요. 그다음 connect 를 하면 돼요.")

    def preflight_pair(self, port):
        self.refuse_pair_for_usb()
        if type(port) is not int or not 1 <= port <= 65535:
            raise MobileError('올바른 페어링 포트를 입력하세요.')
        wireguard_route(self.config.phone_ip)
        try:
            with socket.create_connection((self.config.phone_ip, port), timeout=4):
                pass
        except OSError as exc:
            raise MobileError('휴대폰 페어링 포트에 닿지 않습니다.') from exc

    def connect(self):
        route = self.preflight()
        if self.config.remote_usb:
            return self.connect_usb(route)
        result =self.command('connect', self.config.endpoint, device=False).decode('utf8', 'replace')
        if 'connected to' not in result:
            raise MobileError('ADB 연결이 승인되지 않았습니다. 휴대폰 페어링/인증을 확인하세요.')
        if self.command('get-state').strip() != b'device':
            raise MobileError('휴대폰이 offline/unauthorized 상태입니다.')
        serial = self.command('shell', 'getprop', 'ro.serialno').decode().strip()
        if not serial or (self.config.android_serial and serial != self.config.android_serial):
            raise MobileError('등록된 휴대폰과 실제 장치가 다릅니다.')
        return {'connected': True, 'endpoint': self.config.endpoint, 'android_serial': serial,
                'android_version': self.command('shell', 'getprop', 'ro.build.version.release').decode().strip(),
                'route': route}

    def connect_usb(self, route):
        """USB phone behind the tunnel: no adb connect; check the serial's state in `adb devices`."""
        serial = self.config.android_serial
        try:
            listing = self.command('devices', device=False, timeout=20).decode('utf8', 'replace')
        except (MobileError, subprocess.TimeoutExpired) as exc:
            raise MobileError('B PC 의 adb 가 대답하지 않아요. 터널 창을 닫고 start-phone-tunnel.cmd 를 다시 켜 주세요.') from exc
        state = parse_devices(listing).get(serial)
        if state is None:
            raise MobileError(f'B PC 에 폰이 USB 로 연결돼 있지 않아요(일련번호 {serial}). '
                              '케이블을 다시 꽂고 B PC 에서 adb devices 로 보이는지 확인해 주세요.')
        if state == 'unauthorized':
            raise MobileError("폰 화면에서 'USB 디버깅 허용'을 눌러 주세요('이 컴퓨터에서 항상 허용'도 체크).")
        if state == 'offline':
            raise MobileError('폰이 offline 상태예요. 폰 화면 잠금을 풀고 USB 케이블을 뽑았다 다시 꽂아 주세요. '
                              '그래도 같으면 충전 전용이 아닌 데이터 케이블인지 확인해 주세요.')
        if state != 'device':
            raise MobileError(f'폰 상태가 {state} 이에요. 폰 화면 잠금을 풀고 케이블을 다시 꽂아 주세요.')
        return {'connected': True, 'transport': REMOTE_USB, 'endpoint': self.config.label, 'android_serial': serial,
                'android_version': self.command('shell', 'getprop', 'ro.build.version.release').decode().strip(),
                'route': route}

    def push(self, local, remote, digest):
        if not re.fullmatch(r'/sdcard/Movies/Hotpost/[a-f0-9]{32}/(?:final\.mp4|cover\.png)', remote):
            raise MobileError('허용된 휴대폰 영상 폴더가 아닙니다.')
        self.command('shell', 'mkdir', '-p', remote.rsplit('/', 1)[0])
        self.command('push', str(local), remote, timeout=240)
        actual = self.command('shell', 'toybox', 'sha256sum', remote).decode().split()[0]
        if actual != digest:
            raise MobileError('휴대폰에 전송된 파일 SHA가 다릅니다.')
        self.command('shell', 'am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE', '-d', 'file://'+remote)

    def video_uri(self, remote):
        # Remote is generated internally and checked by push(), never a user path.
        if not re.fullmatch(r'/sdcard/Movies/Hotpost/[a-f0-9]{32}/final\.mp4', remote):
            raise MobileError('올바른 전송 영상 경로가 아닙니다.')
        canonical = self.command('shell', 'readlink', '-f', remote).decode().strip()
        if canonical != '/storage/emulated/0' + remote.removeprefix('/sdcard'):
            raise MobileError('전송 영상의 실제 저장 경로가 예상과 다릅니다.')
        result = self.command('shell', 'content', 'query', '--uri', 'content://media/external/video/media',
                              '--projection', '_id', '--where', '"_data=\''+canonical+'\'"').decode('utf8', 'replace')
        ids = re.findall(r'_id=(\d+)\b', result)
        if len(ids) != 1:
            raise MobileError('갤러리의 전송 영상 등록을 확인하지 못했습니다. 잠시 후 transfer를 다시 확인하세요.')
        return 'content://media/external/video/media/'+ids[0]

    def open_video(self, uri, package):
        if not re.fullmatch(r'content://media/external/video/media/\d+', uri) or package not in ('com.instagram.android','com.instagram.basel'):
            raise MobileError('허용된 영상 공유 대상이 아닙니다.')
        answer = self.command('shell', 'am', 'start', '-a', 'android.intent.action.SEND', '-t', 'video/mp4',
                              '--eu', 'android.intent.extra.STREAM', uri, '--grant-read-uri-permission', '-p', package)
        if b'Error:' in answer or b'Exception' in answer:
            raise MobileError('이 앱 버전이 영상 공유 인텐트를 열지 못했습니다. inspect로 실제 화면 경로를 확인하세요.')


def parse_screen(xml):
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise MobileError('현재 Android 화면 구조를 읽지 못했습니다.') from exc
    nodes = []
    for element in root.iter('node'):
        a = element.attrib
        bounds = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', a.get('bounds',''))
        if not bounds or a.get('enabled','true') != 'true' or a.get('visible-to-user','true') == 'false':
            continue
        x,y,r,b = map(int,bounds.groups())
        if r <= x or b <= y:
            continue
        nodes.append({'index':len(nodes),'text':a.get('text',''),'description':a.get('content-desc',''),
                      'resource_id':a.get('resource-id',''),'class':a.get('class',''),
                      'package':a.get('package',''),'bounds':[x,y,r,b]})
    return nodes


def focused_package(dumpsys):
    """Package of the window that has input focus, read from `dumpsys window`.

    uiautomator2's app_current() can name a background app (seen on Samsung Android 17),
    so the system's own focus record is used. Popups/transitions fall back to the focused app."""
    for key in ('mCurrentFocus', 'mFocusedApp'):
        match = re.search(key+r'=\S+\{[^}]*?\bu\d+ ([A-Za-z0-9_.]+)/', dumpsys)
        if match:
            return match.group(1)
    raise MobileError('현재 포커스된 앱을 확인하지 못했습니다.')


def stable_screen_nodes(nodes):
    # Navigation uses node indices too: normalize those together with the hash.
    edge_package = 'com.sec.android.app.launcher'
    system_package = 'com.android.systemui'
    content = [n for n in nodes if n['package'] not in (edge_package,system_package)]
    edge = [n for n in nodes if n['package']==edge_package]
    system = [n for n in nodes if n['package']==system_package]
    return [{**n,'index':i} for i,n in enumerate(content+edge+system)]


def screen_fingerprint(package, nodes):
    # Android can reorder the status bar and Samsung's persistent Edge handle
    # around the app window. Their positions must not renumber an unchanged app.
    # Keep every other window in order, including keyboards and permission dialogs.
    relevant = [{k:v for k,v in n.items() if k!='index'} for n in nodes
                if n['package']!='com.android.systemui']
    edge_package = 'com.sec.android.app.launcher'
    edge = [n for n in relevant if n['package']==edge_package]
    content = [n for n in relevant if n['package']!=edge_package]
    fingerprint = json.dumps({'package':package,'nodes':content,'edge_panel':edge},
                             ensure_ascii=False,sort_keys=True)
    return hashlib.sha256(fingerprint.encode()).hexdigest()


class AndroidUI:
    def __init__(self, target):
        # target: a DeviceConfig (either transport) or, as before, a WireGuard "ip:port" endpoint.
        if isinstance(target, DeviceConfig):
            self.device = ui_device(target)
        else:
            import uiautomator2 as u2
            self.device = u2.connect(target)

    def screen(self):
        xml = self.device.dump_hierarchy()
        package = focused_package(self.device.shell(['dumpsys','window']).output)
        nodes = stable_screen_nodes(parse_screen(xml))
        # A status-bar clock tick is not a changed composer; app content/bounds are.
        return {'xml':xml,'sha256':screen_fingerprint(package,nodes),
                'package':package,'nodes':nodes}

    def capture(self, folder, label):
        folder.mkdir(parents=True, exist_ok=True)
        screen = self.screen()
        self.device.screenshot(str(folder/(label+'.png')))
        (folder/(label+'.xml')).write_text(screen['xml'],'utf8')
        atomic_json(folder/(label+'.json'), {k:v for k,v in screen.items() if k!='xml'})
        return screen

    def tap(self, node):
        x,y,r,b = node['bounds']
        self.device.click((x+r)//2,(y+b)//2)

    def set_text(self, node, text):
        selector = {'className':node['class']}
        if node['resource_id']:
            selector['resourceId'] = node['resource_id']
        else:
            selector['text'] = node['text']
        control = self.device(**selector)
        if control.count != 1:
            raise MobileError('한글 본문을 입력할 작성칸 하나를 확인하지 못했습니다.')
        control.set_text(text, timeout=5)  # Unicode JSON-RPC; never adb input text.
        if control.get_text() != text:
            raise MobileError('입력된 한글/이모지 본문이 원문과 다릅니다.')

    def get_text(self, node):
        # Android's XML hierarchy replaces supplementary emoji with dots on some phones.
        control = self.device(className=node['class'], resourceId=node['resource_id'])
        if control.count != 1:
            raise MobileError('본문 입력칸 하나를 확인하지 못했습니다.')
        return control.get_text()

    def open_app(self, package):
        if package not in ('com.instagram.android','com.instagram.basel'):
            raise MobileError('Instagram/Edits만 제어합니다.')
        self.device.app_start(package)
