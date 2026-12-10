# 원격 USB 폰 (다른 PC에 꽂은 폰)

폰을 다른 PC(B)에 USB로 꽂아 두고, 이 서비스가 도는 PC(A)에서 B를 거쳐 조작하는 방식의 규칙 원본이다. 무선(WireGuard) 방식은 [MOBILE_REELS_WIREGUARD.md](MOBILE_REELS_WIREGUARD.md)와 [PHONE_SETUP.md](PHONE_SETUP.md)가 그대로 원본이며 이 문서는 그 방식을 바꾸지 않는다. B PC 준비 순서(비개발자용)는 작업실의 `PHONE_SETUP_B.md`에 있다.

## 구조

```
A의 hotpost(adb 클라이언트·uiautomator2) → 127.0.0.1:5038 → SSH 터널 → B의 127.0.0.1:5037(B의 adb 서버) → USB → 폰
```

- 폰에는 WireGuard도 무선 디버깅도 쓰지 않는다. USB 디버깅만 켠다.
- A의 모든 adb 호출은 `adb -H 127.0.0.1 -P 5038 -s <USB 일련번호> ...`로 간다. A의 기본 adb 서버(5037, 무선 방식 폰)는 건드리지 않는다. `-H 127.0.0.1`이면 adb 클라이언트가 서버를 새로 띄우지 않는다("cannot start server on remote host").
- 화면 제어(uiautomator2 3.7.0)는 adb 서버의 전송 통로(`create_connection` → `tcp:<포트>`)로 폰 안 서버에 붙고 `adb forward`의 로컬 포트를 쓰지 않는다. 그래서 같은 터널 하나로 화면 읽기·탭·한글 입력·스크린샷·u2 초기 설치가 된다. 연결은 `hotpost.mobile_device.ui_device(config)`가 터널 주소를 직접 넘겨 만들며 전역 환경변수를 바꾸지 않는다.

## 왜 ADB 포트를 열지 않나

adb 서버는 인증이 없다. 포트가 네트워크에 열리면 그 주소에 닿는 누구나 폰을 조작할 수 있다. 그래서 B의 adb 서버는 B 자신(127.0.0.1)에서만 듣고, A는 키 인증된 SSH 안으로만 들어간다. A 쪽 5038도 127.0.0.1에만 열린다. B의 방화벽은 22번(SSH)만 A 주소에서 받는다. B의 SSH 서버는 키 접속을 확인한 뒤 비밀번호 로그인을 끈다(`C:\ProgramData\ssh\sshd_config` 맨 위에 `PasswordAuthentication no`, `Restart-Service sshd`). 방화벽만으로는 A의 주소가 바뀌거나 다른 기기에 넘어가면 보호가 사라지기 때문이다.

## 설정 형식

기기 설정 파일(작업실 `data\.mobile-device.json` 또는 `data\mobile-devices\<이름>.json`):

```json
{"transport": "remote_usb", "android_serial": "R3CX12ABCDE", "adb_server_port": 5038}
```

- `transport`가 없거나 `wireguard`면 기존 무선 방식이다. 기존 파일(`phone_ip`·`adb_port`·`vpn_network`·`android_serial`)은 고치지 않아도 그대로 읽히고, 저장해도 같은 네 키만 쓴다.
- `adb_server_port`는 A 쪽 터널 포트다(기본 5038, 5037 금지). `start-phone-tunnel.cmd`와 같은 값이어야 한다.
- 같은 폰을 두 이름으로 등록하지 못한다. 원격 USB 폰은 USB 일련번호로 비교한다.

## 명령 (작업실에서)

1. 터널 켜기: `start-phone-tunnel.cmd`를 더블클릭하고 창을 열어 둔다. SSH 별칭 `hotpost-phone-b`(A의 `%USERPROFILE%\.ssh\config`)로 B에 접속해 `-L 127.0.0.1:5038:127.0.0.1:5037`을 열고 B에서 `adb track-devices`를 돌린다. 이 명령은 B의 adb 서버를 켜고 창이 열린 동안 세션을 유지한다. 단일 프로그램 호출이라 B의 기본 SSH 셸이 cmd든 PowerShell이든 같다. 창을 닫으면 터널이 닫힌다.
2. 처음 한 번: `.\hp mobile_reels_cli configure --remote-usb --serial <일련번호>` (포트를 바꿨으면 `--adb-server-port <포트>`). 일련번호는 B에서 `adb devices` 첫 칸이다.
3. 확인: `.\hp mobile_reels_cli connect`. `doctor`·`devices`에 `transport`가 보인다.
4. 그 뒤 `inspect`·`transfer`·`open` 등 나머지 명령은 무선 방식과 같다. `pair`는 쓰지 않는다(호출하면 안내만 나온다).

## 오류별 조치

| 문구 | 조치 |
|---|---|
| B PC 로 가는 연결(터널)이 꺼져 있어요 | 작업실의 `start-phone-tunnel.cmd`를 켠다. 창이 바로 닫히면 그 창의 안내(별칭·B 전원·키·5038 사용 중)를 본다. |
| B PC 의 adb 가 대답하지 않아요 | 터널 창을 닫고 다시 켠다. B에서 `adb version`이 되는지(PATH) 본다. |
| B PC 에 폰이 USB 로 연결돼 있지 않아요 | 케이블을 다시 꽂는다. 충전 전용 케이블이면 바꾼다. B에서 `adb devices`에 보이는지 본다. 일련번호가 바뀌었으면 `configure --remote-usb`를 다시 한다. |
| 폰 화면에서 'USB 디버깅 허용'을 눌러 주세요 | 폰 잠금을 풀고 허용 창에서 "이 컴퓨터에서 항상 허용"을 체크해 누른다. |
| 폰이 offline 상태예요 | 폰 잠금 해제, 케이블 다시 꽂기, 데이터 케이블 확인. 그래도 같으면 터널 창을 껐다 켠다. |

A와 B의 adb 버전 첫 줄(`Android Debug Bridge version 1.0.41`)이 같아야 한다. 다르면 A의 클라이언트가 B의 서버를 끄려 해 연결이 끊긴다.

## 무선 방식과의 차이

- 페어링·연결 포트가 없다. 폰을 다시 꽂거나 Wi-Fi가 바뀌어도 포트가 바뀌지 않는다.
- 폰 식별은 USB 일련번호 하나다. `connect`는 `adb connect` 대신 B의 `adb devices`에서 그 번호가 `device`인지 본다.
- WireGuard 경로 검사 대신 A의 127.0.0.1:<터널 포트>가 열려 있는지 본다.

## 한계

- B가 켜져 있고(절전·최대 절전 끄기), 폰이 B에 꽂혀 있고, 터널 창이 열려 있어야 한다.
- 폰 화면 잠금이 걸리면 화면 제어가 멈춘다. 폰이나 B를 새로 켜거나 USB 디버깅 승인이 풀리면 폰 화면에서 다시 허용해야 한다.
- 영상 전송은 A → SSH → B → USB 순서라 두 PC 사이 회선 속도에 따른다.
