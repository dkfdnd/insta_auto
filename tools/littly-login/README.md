# Windows 리틀리 계정 전환

Windows 사용자별 자격 증명 관리자에 `Hotpost/Littly/<인스타 계정>`으로 저장한다. Chrome 확장은 **돌** 프로필에만 설치한다. 로컬 명령은 계정명만 예약하며, 확장은 현재 활성 탭의 최상위 `https://app.litt.ly/login` 폼에서만 그 요청을 받아 한 번 제출한다.

## 처음 한 번

1. PowerShell에서 `./tools/littly-login/setup.ps1 -RegisterChromeHost`를 실행해 로컬 도우미를 빌드하고 현재 Windows 사용자에 Chrome 호스트를 등록한다. 도우미 폴더는 `%USERPROFILE%\Hotpost\LittlyLogin`이다. Claude·Codex 같은 스토어형 앱이 AppData에 쓴 파일은 앱 전용 폴더로 옮겨져 Chrome이 찾지 못하므로 AppData 아래에 두지 않는다(2026-11-16 `host_not_found` 원인). 같은 이유로 에이전트 앱 안에서 실행한 레지스트리 등록은 그 앱 안에서만 보일 수 있으므로, 등록 뒤 일반 PowerShell(또는 앱 밖 프로세스)에서 `reg query HKCU\Software\Google\Chrome\NativeMessagingHosts\com.hotpost.littly_login` 값이 위 폴더의 json인지 확인하고, 다르면 일반 PowerShell에서 `reg add`로 맞춘다.
2. Chrome **돌** 프로필의 확장 관리 화면에서 이 폴더의 `extension`을 압축해제된 확장으로 로드한다. 설치 결과의 확장 ID를 설정 스크립트 출력과 대조한다.
3. 도우미의 `register ACCOUNT EMAIL` 명령에 비밀번호를 숨김 프롬프트로 한 번 입력한다. 비밀번호를 명령줄 인수로 전달하지 않는다. `status ACCOUNT`는 등록 여부만 출력한다.

## 전환

1. 현재 리틀리 세션이 대상 계정이면 재사용한다. 계정 전환이 필요하면 기존 Chrome **돌**의 리틀리에서 로그아웃하고, 정확한 로그인 탭을 브라우저 도구의 탭 CDP 기능(`Page.bringToFront`)으로 활성화한다. 요청을 넣기 전에 해당 탭을 새로고침해 `data-hotpost-littly-login`이 `idle`인지 확인한다. `extension_unavailable`은 그 탭이 Chrome 창의 실제 활성 탭이 아니라는 뜻이다. 브라우저 도구가 새로 만든 탭은 `hasFocus`·`visible`이 참으로 보여도 실제로는 활성 탭이 아닐 수 있으므로, 창에서 실제로 앞에 있는 기존 탭을 로그인 화면으로 이동해 쓴다(2026-11-16 확인). `host_not_found`는 아래 처음 한 번의 도우미 폴더·레지스트리 확인 대상이다.
2. `%USERPROFILE%\Hotpost\LittlyLogin\LittlyLogin.exe queue ACCOUNT` 후 45초 안에 같은 탭을 한 번 새로고침한다. 확장이 폼에 입력하고 로그인 버튼을 한 번 누른다. 요청은 사용 즉시 소진되며 중복 예약은 거절한다.
3. 관리 화면에서 마케팅 → 인스타 DM 자동 발송을 열고 연결된 계정이 요청과 같은지 대조한다. 주소가 다르거나 폼이 바뀌거나 추가 인증이 나오면 멈춘다. 제출 결과가 불명확하면 상태를 먼저 읽고 재시도하지 않는다.
