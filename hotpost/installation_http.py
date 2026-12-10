"""Setup settings are writable only from the installed machine's local UI."""
import ipaddress
import hashlib
import json
from urllib.parse import urlsplit

from .installation_settings import read, save, SetupConflict
from .littly_credentials import password_is_stored, store_credential
from .state_lock import file_lock


class InstallationHTTP:
    def installation_can_save(self):
        host = urlsplit('http://'+self.headers.get('Host','')).hostname
        return (host in {'localhost','127.0.0.1','::1'}
                and ipaddress.ip_address(self.client_address[0]).is_loopback
                and not any(self.headers.get(k) for k in ('CF-Connecting-IP','X-Forwarded-For','Forwarded')))

    def installation_request(self, settings):
        path = urlsplit(self.path).path
        credential = path == '/api/installation/littly-credential'
        if path != '/api/installation' and not credential:
            return False
        writable = self.installation_can_save()
        if not credential and self.command in ('GET','HEAD'):
            result = read(settings.data_dir)
            if not writable:
                # Saved login identifiers belong to this machine's local setup.
                result['values'] = {key:value for key,value in result['values'].items() if key!='littly_logins'}
            if writable:
                # Scope browser drafts to this installation without exposing its path.
                result['draft_scope'] = hashlib.sha256(str(settings.data_dir.resolve()).encode('utf8')).hexdigest()[:24]
                result['littly_password_status'] = self.littly_password_statuses(result['values'])
                from .cookie_work import ACCOUNTS, CookieWork
                registered = result['values']['publication_accounts']
                result['cookie_work'] = {**CookieWork(settings.data_dir).status(),
                                         'accounts': [a for a in ACCOUNTS if a in registered]}
            self._json({**result,'can_save':writable})
            return True
        self.close_connection = True
        if self.command != 'PUT':
            self._json({'error':'지원하지 않는 설정 요청입니다.'},405)
            return True
        origin = urlsplit(self.headers.get('Origin',''))
        if not writable or origin.scheme not in ('http','https') or origin.netloc != self.headers.get('Host'):
            self._json({'error':'초기 설정 저장은 설치한 PC의 로컬 화면에서 진행해 주세요.'},403)
            return True
        try:
            size = int(self.headers.get('Content-Length','0'))
            if not 0 < size <= 8192:
                raise ValueError('설정 입력 크기를 확인하세요.')
            payload = json.loads(self.rfile.read(size))
            if credential:
                self.save_littly_credential(settings.data_dir, payload)
                self._json({'stored': True})
            else:
                self._json({**save(settings.data_dir,payload),'can_save':True})
        except SetupConflict as error:
            self._json({'error':str(error)},409)
        except (ValueError,TypeError) as error:
            self._json({'error':str(error)},400)
        except OSError:
            message = ('이 PC의 Windows 자격 증명 관리자에 저장하지 못했어요.' if credential
                       else '이 PC에 연결 정보를 저장하지 못했어요.')
            self._json({'error':message},503)
        return True

    @staticmethod
    def littly_password_statuses(values):
        statuses = {}
        for account, route in values.get('littly_logins', {}).items():
            if route.get('provider') == 'email' and route.get('account_hint'):
                try:
                    statuses[account] = password_is_stored(account, route['account_hint'])
                except OSError:
                    statuses[account] = None
        return statuses

    @staticmethod
    def save_littly_credential(root, payload):
        if (not isinstance(payload, dict) or set(payload) != {'revision','account','password'}
                or type(payload['revision']) is not int or not isinstance(payload['account'], str)):
            raise ValueError('리틀리 비밀번호를 저장할 계정을 확인해 주세요.')
        account = payload['account']
        with file_lock(root/'monetization/product-admission.lock'):
            current = read(root)
            if current['revision'] != payload['revision']:
                raise SetupConflict('다른 화면에서 설정이 변경됐어요. 새로고침한 뒤 확인해 주세요.')
            values = current['values']
            route = values.get('littly_logins', {}).get(account, {})
            if account not in values['publication_accounts'] or route.get('provider') != 'email':
                raise ValueError('등록한 게시 계정에서 리틀리 직접 입력을 선택해 주세요.')
            store_credential(account, route['account_hint'], payload['password'])
