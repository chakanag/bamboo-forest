"""
테스트용 가짜 패스키 기기

브라우저의 navigator.credentials.create/get처럼 서버가 준 publicKey 설정을 받아 실제로 서명한
응답을 만듭니다. 출처·챌린지·화면 잠금 확인 여부를 바꿔 잘못된 응답도 만들 수 있습니다.
"""

import hashlib
import json
import secrets
from typing import Optional

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

ORIGIN = "https://salstar.test"


class PasskeyDevice:
    def __init__(self, origin: str = ORIGIN, verified: bool = True, synced: bool = True):
        self.origin = origin
        self.verified = verified
        self.synced = synced
        self.keys: dict[str, tuple[ec.EllipticCurvePrivateKey, bytes, str]] = {}

    def _client_data(self, kind: str, challenge: str) -> bytes:
        return json.dumps(
            {"type": kind, "challenge": challenge, "origin": self.origin, "crossOrigin": False}
        ).encode()

    def _auth_data(self, rp_id: str, extra: bytes = b"") -> bytes:
        flags = 0x01 | (0x04 if self.verified else 0) | (0x18 if self.synced else 0)
        if extra:
            flags |= 0x40
        return hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + b"\0" * 4 + extra

    def create(self, options: dict) -> dict:
        key = ec.generate_private_key(ec.SECP256R1())
        numbers = key.public_key().public_numbers()
        credential_id = secrets.token_bytes(16)
        cose = {
            1: 2,
            3: -7,
            -1: 1,
            -2: numbers.x.to_bytes(32, "big"),
            -3: numbers.y.to_bytes(32, "big"),
        }
        attested = (
            b"\0" * 16 + len(credential_id).to_bytes(2, "big") + credential_id + cbor2.dumps(cose)
        )
        rp_id = options["rp"]["id"]
        cid = bytes_to_base64url(credential_id)
        self.keys[cid] = (key, base64url_to_bytes(options["user"]["id"]), rp_id)
        return {
            "id": cid,
            "rawId": cid,
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(
                    self._client_data("webauthn.create", options["challenge"])
                ),
                "attestationObject": bytes_to_base64url(
                    cbor2.dumps(
                        {"fmt": "none", "attStmt": {}, "authData": self._auth_data(rp_id, attested)}
                    )
                ),
            },
            "clientExtensionResults": {},
        }

    def get(self, options: dict, credential_id: Optional[str] = None) -> dict:
        cid = credential_id or next(iter(self.keys))
        key, handle, rp_id = self.keys[cid]
        client_data = self._client_data("webauthn.get", options["challenge"])
        auth_data = self._auth_data(rp_id)
        signature = key.sign(
            auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
        )
        return {
            "id": cid,
            "rawId": cid,
            "type": "public-key",
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "authenticatorData": bytes_to_base64url(auth_data),
                "signature": bytes_to_base64url(signature),
                "userHandle": bytes_to_base64url(handle),
            },
            "clientExtensionResults": {},
        }
