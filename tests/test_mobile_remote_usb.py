"""Remote USB phone (PC B's adb server through an SSH tunnel) next to the unchanged WireGuard path."""
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from hotpost import mobile_device as mobile
from hotpost.mobile_device import AdbDevice, DeviceConfig, DeviceRegistry, MobileError


ROOT = Path(__file__).resolve().parents[1]
SERIAL = 'R3CX12ABCDE'


def remote(**kwargs):
    return DeviceConfig(transport='remote_usb', android_serial=SERIAL, **kwargs)


def test_validation_of_both_transports():
    assert remote().validate().adb_server_port == 5038
    assert remote(adb_server_port=6001).validate().label == f'usb:{SERIAL}@127.0.0.1:6001'
    with pytest.raises(MobileError, match='USB 일련번호'):
        DeviceConfig(transport='remote_usb').validate()
    with pytest.raises(MobileError, match='USB 일련번호'):
        DeviceConfig(transport='remote_usb', android_serial='10.9.0.5 x').validate()
    for port in (5037, 80, 70000, '5038'):
        with pytest.raises(MobileError, match='터널 포트'):
            remote(adb_server_port=port).validate()
    with pytest.raises(MobileError, match='연결 방식'):
        DeviceConfig('10.9.0.5', 4000, transport='usb').validate()
    # remote_usb never needs a phone IP, and never yields one to adb/u2.
    with pytest.raises(MobileError, match='IP 주소로 연결하지'):
        remote().endpoint
    # WireGuard checks and messages are unchanged.
    assert DeviceConfig('10.9.0.5', 4000).validate().endpoint == '10.9.0.5:4000'
    with pytest.raises(MobileError, match='^휴대폰의 WireGuard IP와 ADB 연결 포트가 필요합니다.$'):
        DeviceConfig().validate()
    with pytest.raises(MobileError, match='^WireGuard 사설 대역 안의 휴대폰 IP와 올바른 포트가 필요합니다.$'):
        DeviceConfig('10.8.0.5', 4000).validate()


def test_existing_wireguard_file_reads_and_saves_byte_for_byte(tmp_path):
    original = {'phone_ip': '10.9.0.50', 'adb_port': 41387, 'vpn_network': '10.9.0.0/24', 'android_serial': SERIAL}
    path = tmp_path / '.mobile-device.json'
    # Exactly what the previous atomic_json wrote: write_text(json.dumps(asdict(config), ensure_ascii=False, indent=2)).
    path.write_text(json.dumps(original, ensure_ascii=False, indent=2), 'utf8')
    old_bytes = path.read_bytes()
    config = DeviceConfig.load(path)
    assert config.transport == 'wireguard' and not config.remote_usb and config.endpoint == '10.9.0.50:41387'
    config.save(path)
    assert path.read_bytes() == old_bytes
    # Older, shorter files keep loading too.
    path.write_text(json.dumps({'phone_ip': '10.9.0.2', 'adb_port': 12345}), 'utf8')
    assert DeviceConfig.load(path).validate().vpn_network == '10.9.0.0/24'
    assert mobile.adb_args(DeviceConfig.load(path)) == ['-s', '10.9.0.2:12345']


def test_remote_file_has_only_its_own_keys(tmp_path):
    path = tmp_path / '.mobile-device.json'
    remote().save(path)
    assert json.loads(path.read_text('utf8')) == {'transport': 'remote_usb', 'android_serial': SERIAL, 'adb_server_port': 5038}
    loaded = DeviceConfig.load(path)
    assert loaded.remote_usb and loaded.validate().android_serial == SERIAL


def fake_adb(monkeypatch, outputs):
    calls = []

    def execute(args, **kwargs):
        calls.append(list(args))
        for key, value in outputs.items():
            if key in args:
                return value(args) if callable(value) else value
        return b''
    monkeypatch.setattr(mobile, 'run', execute)
    monkeypatch.setattr(mobile, 'tunnel_open', lambda port: True)
    return calls


def test_every_remote_adb_call_goes_to_the_tunnel_with_the_serial(monkeypatch, tmp_path):
    adb = AdbDevice(remote(), executable='adb-fixture')
    digest = 'a' * 64
    remote_dir = '/sdcard/Movies/Hotpost/' + 'b' * 32
    calls = fake_adb(monkeypatch, {
        'devices': f'List of devices attached\n{SERIAL}\tdevice\n'.encode(),
        'ro.build.version.release': b'17\n',
        'sha256sum': (digest + '  x\n').encode(),
        'readlink': ('/storage/emulated/0/Movies/Hotpost/' + 'b' * 32 + '/final.mp4\n').encode(),
        'query': b'Row: 0 _id=42\n'})
    answer = adb.connect()
    assert answer['connected'] and answer['transport'] == 'remote_usb' and answer['android_serial'] == SERIAL
    adb.push(tmp_path / 'final.mp4', remote_dir + '/final.mp4', digest)
    assert adb.video_uri(remote_dir + '/final.mp4') == 'content://media/external/video/media/42'
    adb.open_video('content://media/external/video/media/42', 'com.instagram.basel')
    assert calls[0] == ['adb-fixture', '-H', '127.0.0.1', '-P', '5038', 'devices']
    for call in calls[1:]:
        assert call[:7] == ['adb-fixture', '-H', '127.0.0.1', '-P', '5038', '-s', SERIAL], call
    assert not any('connect' in call or '5037' in call for call in calls)


def test_wireguard_adb_prefix_is_unchanged(monkeypatch):
    adb = AdbDevice(DeviceConfig('10.9.0.7', 39211), executable='adb-fixture')
    calls = []
    monkeypatch.setattr(mobile, 'run', lambda args, **kwargs: calls.append(list(args)) or b'')
    adb.command('shell', 'true')
    adb.command('devices', device=False)
    assert calls == [['adb-fixture', '-s', '10.9.0.7:39211', 'shell', 'true'], ['adb-fixture', 'devices']]


def test_closed_tunnel_is_explained_before_any_adb_call(monkeypatch):
    adb = AdbDevice(remote(), executable='adb-fixture')
    monkeypatch.setattr(mobile, 'tunnel_open', lambda port: False)
    monkeypatch.setattr(mobile, 'run', lambda *a, **k: pytest.fail('adb must not run'))
    monkeypatch.setattr(mobile, 'wireguard_route', lambda ip: pytest.fail('no WireGuard check for remote USB'))
    with pytest.raises(MobileError) as error:
        adb.connect()
    assert str(error.value) == 'B PC 로 가는 연결(터널)이 꺼져 있어요. 작업실의 start-phone-tunnel.cmd 를 먼저 켜 주세요.'
    with pytest.raises(MobileError, match='터널'):
        mobile.ui_device(remote())


@pytest.mark.parametrize('listing,message', [
    ('List of devices attached\n\n', 'B PC 에 폰이 USB 로 연결돼 있지 않아요'),
    ('List of devices attached\nOTHER123\tdevice\n', 'B PC 에 폰이 USB 로 연결돼 있지 않아요'),
    (f'List of devices attached\n{SERIAL}\tunauthorized\n', "폰 화면에서 'USB 디버깅 허용'을 눌러 주세요"),
    (f'List of devices attached\n{SERIAL}\toffline\n', '충전 전용이 아닌 데이터 케이블'),
    (f'* daemon started successfully\nList of devices attached\n{SERIAL}\tno permissions\n', '폰 상태가 no'),
])
def test_device_states_are_explained(monkeypatch, listing, message):
    fake_adb(monkeypatch, {'devices': listing.encode()})
    with pytest.raises(MobileError, match=message):
        AdbDevice(remote(), executable='adb-fixture').connect()


def test_tunnel_open_but_adb_silent(monkeypatch):
    monkeypatch.setattr(mobile, 'tunnel_open', lambda port: True)

    def fail(args, **kwargs):
        raise MobileError('장치 명령이 실패했습니다: cannot connect')
    monkeypatch.setattr(mobile, 'run', fail)
    with pytest.raises(MobileError, match='B PC 의 adb 가 대답하지 않아요'):
        AdbDevice(remote(), executable='adb-fixture').connect()


def test_pairing_is_not_used_for_remote_usb(monkeypatch):
    monkeypatch.setattr(mobile, 'run', lambda *a, **k: pytest.fail('adb must not run'))
    adb = AdbDevice(remote(), executable='adb-fixture')
    with pytest.raises(MobileError, match='페어링이 필요 없어요'):
        adb.pair(37000, '123456')


def test_ui_device_uses_the_tunnel_client_without_touching_globals(monkeypatch):
    import adbutils
    import uiautomator2
    seen = []
    monkeypatch.setattr(mobile, 'tunnel_open', lambda port: True)
    monkeypatch.setattr(uiautomator2, 'connect', lambda target: seen.append(target) or 'u2-device')
    monkeypatch.delenv('ANDROID_ADB_SERVER_PORT', raising=False)
    assert mobile.ui_device(remote(adb_server_port=6001)) == 'u2-device'
    device = seen[0]
    assert isinstance(device, adbutils.AdbDevice) and device.serial == SERIAL
    assert (device._client.host, device._client.port) == ('127.0.0.1', 6001)
    assert adbutils.adb.port == 5037 and 'ANDROID_ADB_SERVER_PORT' not in __import__('os').environ
    assert mobile.ui_device(DeviceConfig('10.9.0.7', 39211)) == 'u2-device' and seen[1] == '10.9.0.7:39211'
    assert mobile.AndroidUI(remote()).device == 'u2-device'


def test_registry_compares_usb_phones_by_serial(tmp_path):
    registry = DeviceRegistry(tmp_path)
    registry.save('primary', DeviceConfig('10.9.0.50', 41000, android_serial=SERIAL))
    with pytest.raises(MobileError, match='같은 휴대폰'):
        registry.save('desk', remote())
    registry.save('desk', DeviceConfig(transport='remote_usb', android_serial='OTHER123'))
    registry.save('desk2', DeviceConfig(transport='remote_usb', android_serial='THIRD456'))
    rows = {row['device_id']: row for row in registry.devices()}
    assert rows['primary']['transport'] == 'wireguard' and rows['desk']['transport'] == 'remote_usb'
    assert json.loads((tmp_path / '.mobile-device.json').read_text('utf8')).keys() == {
        'phone_ip', 'adb_port', 'vpn_network', 'android_serial'}


def run_cli(monkeypatch, tmp_path, capsys, *argv):
    from hotpost import mobile_reels_cli as cli
    monkeypatch.setattr(cli, 'load_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(cli, 'pc_wireguard', lambda: [])
    monkeypatch.setattr(sys, 'argv', ['mobile_reels_cli', *argv])
    cli.main()
    return json.loads(capsys.readouterr().out)


def test_cli_configure_both_usages(monkeypatch, tmp_path, capsys):
    answer = run_cli(monkeypatch, tmp_path, capsys, 'configure', '--remote-usb', '--serial', SERIAL)
    assert answer['transport'] == 'remote_usb' and answer['endpoint'] == f'usb:{SERIAL}@127.0.0.1:5038'
    assert json.loads((tmp_path / '.mobile-device.json').read_text('utf8'))['transport'] == 'remote_usb'
    doctor = run_cli(monkeypatch, tmp_path, capsys, 'doctor')
    assert doctor['transport'] == 'remote_usb' and doctor['status'] == 'configured_not_connected'
    devices = run_cli(monkeypatch, tmp_path, capsys, 'devices')['devices']
    assert devices[0]['transport'] == 'remote_usb'

    wireguard = tmp_path / 'wg'
    answer = run_cli(monkeypatch, wireguard, capsys, 'configure', '--phone-ip', '10.9.0.5', '--adb-port', '4000',
                     '--vpn-network', '10.9.0.0/24')
    assert answer == {'saved': True, 'device_id': 'primary', 'config_file': str(wireguard.resolve() / '.mobile-device.json'),
                      'endpoint': '10.9.0.5:4000', 'vpn_network': '10.9.0.0/24', 'connected': False}
    assert json.loads((wireguard / '.mobile-device.json').read_text('utf8')) == {
        'phone_ip': '10.9.0.5', 'adb_port': 4000, 'vpn_network': '10.9.0.0/24', 'android_serial': ''}


@pytest.mark.parametrize('argv,message', [
    (['configure', '--phone-ip', '10.9.0.5'], 'the following arguments are required: --adb-port'),
    (['configure', '--remote-usb'], '--serial'),
    (['configure', '--remote-usb', '--serial', SERIAL, '--adb-port', '4000'], '--phone-ip·--adb-port'),
    (['configure', '--adb-port', '4000', '--serial', SERIAL], '--remote-usb 와 함께만'),
])
def test_cli_configure_rejects_mixed_usages(monkeypatch, tmp_path, capsys, argv, message):
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, tmp_path, capsys, *argv)
    assert message in capsys.readouterr().err
    assert not (tmp_path / '.mobile-device.json').exists()


def test_cli_pair_on_remote_usb_explains(monkeypatch, tmp_path, capsys):
    remote().save(tmp_path / '.mobile-device.json')
    monkeypatch.setattr(mobile, 'run', lambda *a, **k: pytest.fail('adb must not run'))
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(isatty=lambda: False, readline=lambda: '123456\n'))
    with pytest.raises(MobileError, match='페어링이 필요 없어요'):
        run_cli(monkeypatch, tmp_path, capsys, 'pair', '--pairing-port', '37000')


def test_skill_preflight_marks_remote_usb_configured(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('mobile_upload_preflight_remote',
                                                  ROOT / 'skills/hotpost-mobile-upload/scripts/preflight.py')
    preflight = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preflight)
    monkeypatch.setattr('hotpost.config.load_settings', lambda **kwargs: SimpleNamespace(data_dir=tmp_path))
    remote().save(tmp_path / '.mobile-device.json')
    (tmp_path / 'mobile-devices').mkdir()
    (tmp_path / 'mobile-devices/old.json').write_text(json.dumps({'phone_ip': '10.9.0.3', 'adb_port': 2345}), 'utf8')
    (tmp_path / 'mobile-devices/blank.json').write_text(json.dumps({'transport': 'remote_usb'}), 'utf8')
    before = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    devices = {d['device_id']: d for d in preflight.inspect(ROOT)['devices']}
    assert devices['primary'] == {'device_id': 'primary', 'transport': 'remote_usb', 'configured': True,
                                  'identity_saved': True, 'live_connection_checked': False}
    assert devices['old']['transport'] == 'wireguard' and devices['old']['configured']
    assert not devices['old']['identity_saved']
    assert devices['blank']['transport'] == 'remote_usb' and not devices['blank']['configured']
    assert before == {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
