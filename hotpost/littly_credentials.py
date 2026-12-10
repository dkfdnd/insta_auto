"""Manage the Windows credential consumed by the existing Littly login helper."""
import ctypes
from ctypes import wintypes
import os
import re


class Credential(ctypes.Structure):
    _fields_ = [('flags', wintypes.DWORD), ('kind', wintypes.DWORD),
                ('target', wintypes.LPWSTR), ('comment', wintypes.LPWSTR),
                ('last_written', wintypes.FILETIME), ('size', wintypes.DWORD),
                ('blob', ctypes.c_void_p), ('persist', wintypes.DWORD),
                ('attribute_count', wintypes.DWORD), ('attributes', ctypes.c_void_p),
                ('alias', wintypes.LPWSTR), ('username', wintypes.LPWSTR)]


def _credential_api():
    if os.name != 'nt':
        raise OSError('Windows Credential Manager is unavailable')
    return ctypes.WinDLL('Advapi32', use_last_error=True)


def password_is_stored(account, email):
    """Check whether a credential exists for this email without reading its blob."""
    api = _credential_api()
    read = api.CredReadW
    read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                     ctypes.POINTER(ctypes.POINTER(Credential))]
    read.restype = wintypes.BOOL
    free = api.CredFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = None
    pointer = ctypes.POINTER(Credential)()
    if not read(f'Hotpost/Littly/{account}', 1, 0, ctypes.byref(pointer)):
        error = ctypes.get_last_error()
        if error == 1168:  # ERROR_NOT_FOUND
            return False
        raise ctypes.WinError(error)
    try:
        credential = pointer.contents
        return bool(credential.size and credential.username and
                    credential.username.casefold() == email.casefold())
    finally:
        free(pointer)


def store_credential(account, email, password):
    if not re.fullmatch(r'[a-z0-9_][a-z0-9_.]{0,29}', account):
        raise ValueError('리틀리 비밀번호를 저장할 인스타 계정을 확인해 주세요.')
    if len(email) > 160 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('리틀리에 가입한 이메일 주소를 입력해 주세요.')
    if not isinstance(password, str) or not password or any(ord(c) < 32 for c in password):
        raise ValueError('리틀리 비밀번호를 한 줄로 입력해 주세요.')
    try:
        secret = bytearray(password, 'utf-16-le')
    except UnicodeError:
        raise ValueError('리틀리 비밀번호 입력을 확인해 주세요.') from None
    try:
        if len(secret) > 2560:
            raise ValueError('리틀리 비밀번호 길이를 확인해 주세요.')
        blob = (ctypes.c_ubyte * len(secret)).from_buffer(secret)
        write = _credential_api().CredWriteW
        write.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        write.restype = wintypes.BOOL
        credential = Credential(kind=1, target=f'Hotpost/Littly/{account}', size=len(secret),
                                blob=ctypes.addressof(blob), persist=2, username=email)
        if not write(ctypes.byref(credential), 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        secret[:] = b'\x00' * len(secret)
