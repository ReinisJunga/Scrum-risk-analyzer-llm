import os
from cryptography.fernet import Fernet

_fernet_instance: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet_instance
    if _fernet_instance is None:
        key = os.getenv("FERNET_KEY")
        if not key:
            raise RuntimeError("FERNET_KEY nav iestatīts .env failā")
        _fernet_instance = Fernet(key.encode())
    return _fernet_instance


def encrypt_api_key(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode()).decode()


def decrypt_api_key(ciphertext: str) -> str:
    return _get_fernet().decrypt(ciphertext.encode()).decode()


def generate_fernet_key() -> str:
    return Fernet.generate_key().decode()
