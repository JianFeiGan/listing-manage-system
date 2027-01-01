from cryptography.fernet import Fernet

from lms_platform.settings import PlatformSettings


class TokenCipher:
    """基于 Fernet 的对称加解密器，用于凭据与 token 落库加密。"""

    def __init__(self, key: str) -> None:
        # key 非法时 Fernet 直接抛 ValueError
        self._fernet = Fernet(key.encode())

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, token: str) -> str:
        return self._fernet.decrypt(token.encode()).decode()


def get_cipher() -> TokenCipher:
    return TokenCipher(PlatformSettings().credential_encryption_key)  # type: ignore[call-arg]
