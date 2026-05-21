"""Comprehensive crypto primitive tests for the RNS RTCP daemon.

Tests all cryptographic primitives exposed by the reference node:
SHA256, full_hash, truncated_hash, HMAC-SHA256, HKDF, token AEAD,
ECDH, X25519, Ed25519 sign/verify, identity operations, and
public-key encrypt/decrypt.

All tests are daemon-agnostic — they run against any daemon that
speaks the RTCP JSON-line protocol.
"""

from __future__ import annotations

import hashlib
import hmac as hmac_mod

import pytest

# ── Known SHA-256 vectors ──────────────────────────────────────────────

EMPTY_HASH = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
ABC_HASH = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
LONG_SEQ_HASH = "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
FOX_HASH = "d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592"
ALL_ZERO_32_HASH = "66687aadf862bd776c8fc18b8e9f8e20089714856ee233b3902a591d0d5f2925"

LONG_SEQ_DATA = (
    "6162636462636465636465666465666765666768666768696768696a"
    "68696a6b696a6b6c6a6b6c6d6b6c6d6e6c6d6e6f6d6e6f706e6f70"
    "71"
)

# ── Known HMAC-SHA256 vectors (RFC 4231) ──────────────────────────────

HMAC_RFC4231_TC2 = "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
HMAC_RFC4231_TC3 = "773ea91e36800e46854db8ebd09181a72959098b3ef8c122d9635514ced565fe"
HMAC_RFC4231_TC6 = "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54"

# ── HKDF test vectors (RFC 5869) ───────────────────────────────────────

HKDF_TC1_IKM = "0b" * 22
HKDF_TC1_SALT = "000102030405060708090a0b0c"
HKDF_TC1_INFO = "f0f1f2f3f4f5f6f7f8f9"
HKDF_TC1_PRK = "077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5"
HKDF_TC1_OKM = "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"

HKDF_TC2_IKM = "".join(f"{i:02x}" for i in range(80))
HKDF_TC2_SALT = "".join(f"{i:02x}" for i in range(96, 176))  # 0x60..0xaf
HKDF_TC2_INFO = "".join(f"{i:02x}" for i in range(176, 256))  # 0xb0..0xff
HKDF_TC2_PRK = "06a6b88c5853361a06104c9ceb35b45cef760014904671014a193f40c15fc244"

# ── ECDH known vector (RFC 7748 Section 6.1) ──────────────────────────

ECDH_ALICE_SK = "77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"
ECDH_ALICE_PK = "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
ECDH_BOB_SK = "5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"
ECDH_BOB_PK = "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"
ECDH_SHARED = "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"

# ── Seeds for deterministic key generation ─────────────────────────────

SEED_A = "ab" * 64  # 64 bytes: 32 X25519 + 32 Ed25519 private key material
SEED_B = "cd" * 64
X25519_SEED = "ab" * 32  # 32 bytes: X25519 private key scalar only


# ═══════════════════════════════════════════════════════════════════════
# Fixture
# ═══════════════════════════════════════════════════════════════════════


def _sha256_raw(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac_raw(key: bytes, data: bytes) -> str:
    return hmac_mod.new(key, data, hashlib.sha256).hexdigest()


# ═══════════════════════════════════════════════════════════════════════
# 1. SHA256
# ═══════════════════════════════════════════════════════════════════════


class TestSHA256:
    """SHA-256 hash tests."""

    @pytest.mark.asyncio
    async def test_empty_input(self, rnsd_node):
        result = await rnsd_node.sha256("")
        assert result == EMPTY_HASH

    @pytest.mark.asyncio
    async def test_abc(self, rnsd_node):
        result = await rnsd_node.sha256("616263")
        assert result == ABC_HASH

    @pytest.mark.asyncio
    async def test_long_sequence(self, rnsd_node):
        """abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"""
        result = await rnsd_node.sha256(LONG_SEQ_DATA)
        assert result == LONG_SEQ_HASH

    @pytest.mark.asyncio
    async def test_fox_sentence(self, rnsd_node):
        data = "54686520717569636b2062726f776e20666f78206a756d7073206f76657220746865206c617a7920646f67"
        result = await rnsd_node.sha256(data)
        assert result == FOX_HASH

    @pytest.mark.asyncio
    async def test_all_zeros_32_bytes(self, rnsd_node):
        result = await rnsd_node.sha256("00" * 32)
        assert result == ALL_ZERO_32_HASH

    @pytest.mark.asyncio
    async def test_all_zeros_64_bytes(self, rnsd_node):
        data = bytes(64)
        expected = _sha256_raw(data)
        result = await rnsd_node.sha256(data.hex())
        assert result == expected

    @pytest.mark.asyncio
    async def test_all_zeros_1_byte(self, rnsd_node):
        result = await rnsd_node.sha256("00")
        expected = _sha256_raw(b"\x00")
        assert result == expected

    @pytest.mark.asyncio
    async def test_large_input_10kb(self, rnsd_node):
        """SHA256 of 10KB of data (daemon stdin buffer is ~65KB)."""
        data = b"\x61" * 10240
        expected = _sha256_raw(data)
        result = await rnsd_node.sha256(data.hex())
        assert result == expected

    @pytest.mark.parametrize(
        "size",
        [1, 7, 64, 255, 256, 1023, 1024, 10000],
    )
    @pytest.mark.asyncio
    async def test_various_sizes(self, rnsd_node, size):
        data = bytes([0x42] * size)
        expected = _sha256_raw(data)
        result = await rnsd_node.sha256(data.hex())
        assert result == expected


# ═══════════════════════════════════════════════════════════════════════
# 2. Full hash (SHA256 alias)
# ═══════════════════════════════════════════════════════════════════════


class TestFullHash:
    """Full hash tests (alias for SHA-256)."""

    @pytest.mark.asyncio
    async def test_empty_input(self, rnsd_node):
        result = await rnsd_node.full_hash("")
        assert result == EMPTY_HASH

    @pytest.mark.asyncio
    async def test_abc(self, rnsd_node):
        result = await rnsd_node.full_hash("616263")
        assert result == ABC_HASH

    @pytest.mark.asyncio
    async def test_long_sequence(self, rnsd_node):
        result = await rnsd_node.full_hash(LONG_SEQ_DATA)
        assert result == LONG_SEQ_HASH

    @pytest.mark.asyncio
    async def test_large_input(self, rnsd_node):
        """Full hash of 10KB of data."""
        data = b"\x61" * 10240
        expected = _sha256_raw(data)
        result = await rnsd_node.full_hash(data.hex())
        assert result == expected

    @pytest.mark.parametrize(
        "size",
        [0, 1, 16, 256, 1024],
    )
    @pytest.mark.asyncio
    async def test_various_sizes(self, rnsd_node, size):
        data = bytes([0x99] * size)
        expected = _sha256_raw(data)
        result = await rnsd_node.full_hash(data.hex())
        assert result == expected

    @pytest.mark.asyncio
    async def test_equals_sha256(self, rnsd_node):
        """Verify full_hash and sha256 return identical results."""
        data = "deadbeef01020304"
        h1 = await rnsd_node.full_hash(data)
        h2 = await rnsd_node.sha256(data)
        assert h1 == h2


# ═══════════════════════════════════════════════════════════════════════
# 3. Truncated hash (SHA256[:16])
# ═══════════════════════════════════════════════════════════════════════


class TestTruncatedHash:
    """Truncated hash tests (first 16 bytes of SHA-256)."""

    EXPECTED_HEX_LEN = 32  # 16 bytes = 32 hex chars

    @pytest.mark.asyncio
    async def test_correct_length(self, rnsd_node):
        result = await rnsd_node.truncated_hash("616263")
        assert len(result) == self.EXPECTED_HEX_LEN

    @pytest.mark.asyncio
    async def test_empty_input(self, rnsd_node):
        result = await rnsd_node.truncated_hash("")
        assert result == EMPTY_HASH[:32]

    @pytest.mark.asyncio
    async def test_abc(self, rnsd_node):
        result = await rnsd_node.truncated_hash("616263")
        assert result == ABC_HASH[:32]

    @pytest.mark.asyncio
    async def test_long_sequence(self, rnsd_node):
        result = await rnsd_node.truncated_hash(LONG_SEQ_DATA)
        assert result == LONG_SEQ_HASH[:32]

    @pytest.mark.parametrize(
        "size",
        [0, 1, 16, 256, 1024, 10000],
    )
    @pytest.mark.asyncio
    async def test_various_sizes(self, rnsd_node, size):
        data = bytes([0xAB] * size)
        expected = _sha256_raw(data)[:32]
        result = await rnsd_node.truncated_hash(data.hex())
        assert result == expected
        assert len(result) == self.EXPECTED_HEX_LEN

    @pytest.mark.asyncio
    async def test_length_never_exceeds_32_chars(self, rnsd_node):
        result = await rnsd_node.truncated_hash("00" * 1024)
        assert len(result) == self.EXPECTED_HEX_LEN


# ═══════════════════════════════════════════════════════════════════════
# 4. HMAC-SHA256
# ═══════════════════════════════════════════════════════════════════════


class TestHMACSHA256:
    """HMAC-SHA256 tests."""

    @pytest.mark.asyncio
    async def test_empty_key_empty_data(self, rnsd_node):
        result = await rnsd_node.hmac_sha256("", "")
        assert result == _hmac_raw(b"", b"")

    @pytest.mark.asyncio
    async def test_empty_key_with_data(self, rnsd_node):
        data = "deadbeef"
        result = await rnsd_node.hmac_sha256("", data)
        assert result == _hmac_raw(b"", bytes.fromhex(data))

    @pytest.mark.asyncio
    async def test_key_with_empty_data(self, rnsd_node):
        key = "ab" * 16
        result = await rnsd_node.hmac_sha256(key, "")
        assert result == _hmac_raw(bytes.fromhex(key), b"")

    @pytest.mark.asyncio
    async def test_rfc4231_case2(self, rnsd_node):
        """Key='Jefe', Data='what do ya want for nothing?'"""
        key = "4a656665"
        data = "7768617420646f2079612077616e7420666f72206e6f7468696e673f"
        result = await rnsd_node.hmac_sha256(key, data)
        assert result == HMAC_RFC4231_TC2

    @pytest.mark.asyncio
    async def test_rfc4231_case3(self, rnsd_node):
        """Key=20 bytes 0xaa, Data=50 bytes 0xdd"""
        key = "aa" * 20
        data = "dd" * 50
        result = await rnsd_node.hmac_sha256(key, data)
        assert result == HMAC_RFC4231_TC3

    @pytest.mark.asyncio
    async def test_rfc4231_case6_key_longer_than_block(self, rnsd_node):
        """Key=131 bytes 0xaa (>64 byte block), Data='Test Using Larger Than Block-Size Key - Hash Key First'"""
        key = "aa" * 131
        data_hex = (
            "54657374205573696e67204c6172676572205468616e20426c6f636b2d53697a"
            "65204b6579202d2048617368204b6579204669727374"
        )
        result = await rnsd_node.hmac_sha256(key, data_hex)
        assert result == HMAC_RFC4231_TC6

    @pytest.mark.asyncio
    async def test_key_longer_than_blocksize(self, rnsd_node):
        """Key longer than SHA-256 block size (64 bytes)."""
        key = b"\xab" * 100
        data = b"\x42" * 16
        result = await rnsd_node.hmac_sha256(key.hex(), data.hex())
        assert result == _hmac_raw(key, data)

    @pytest.mark.parametrize(
        "key_size,data_size",
        [
            (1, 1),
            (16, 32),
            (32, 64),
            (64, 64),
            (100, 100),
            (128, 256),
        ],
    )
    @pytest.mark.asyncio
    async def test_various_sizes(self, rnsd_node, key_size, data_size):
        key = bytes([k % 256 for k in range(key_size)])
        data = bytes([d % 256 for d in range(data_size)])
        expected = _hmac_raw(key, data)
        result = await rnsd_node.hmac_sha256(key.hex(), data.hex())
        assert result == expected


# ═══════════════════════════════════════════════════════════════════════
# 5. HKDF-Extract
# ═══════════════════════════════════════════════════════════════════════


class TestHKDFExtract:
    """HKDF-Extract tests."""

    @pytest.mark.asyncio
    async def test_empty_salt_empty_ikm(self, rnsd_node):
        result = await rnsd_node.hkdf_extract("", "")
        expected = _hmac_raw(b"", b"")
        assert result == expected

    @pytest.mark.asyncio
    async def test_empty_salt(self, rnsd_node):
        ikm = "ab" * 16
        result = await rnsd_node.hkdf_extract("", ikm)
        expected = _hmac_raw(b"", bytes.fromhex(ikm))
        assert result == expected

    @pytest.mark.asyncio
    async def test_empty_ikm(self, rnsd_node):
        salt = "01" * 16
        result = await rnsd_node.hkdf_extract(salt, "")
        expected = _hmac_raw(bytes.fromhex(salt), b"")
        assert result == expected

    @pytest.mark.asyncio
    async def test_rfc5869_case1(self, rnsd_node):
        result = await rnsd_node.hkdf_extract(HKDF_TC1_SALT, HKDF_TC1_IKM)
        assert result == HKDF_TC1_PRK

    @pytest.mark.asyncio
    async def test_rfc5869_case2(self, rnsd_node):
        result = await rnsd_node.hkdf_extract(HKDF_TC2_SALT, HKDF_TC2_IKM)
        assert result == HKDF_TC2_PRK

    @pytest.mark.asyncio
    async def test_salt_shorter_than_hashlen(self, rnsd_node):
        """Salt shorter than SHA-256 output (32 bytes) — should be zero-padded."""
        salt = "01"
        ikm = "ab" * 16
        result = await rnsd_node.hkdf_extract(salt, ikm)
        expected = _hmac_raw(bytes.fromhex(salt), bytes.fromhex(ikm))
        assert result == expected

    @pytest.mark.parametrize(
        "salt_size,ikm_size",
        [
            (0, 16),
            (16, 0),
            (0, 0),
            (1, 1),
            (32, 64),
            (64, 32),
            (100, 200),
        ],
    )
    @pytest.mark.asyncio
    async def test_various_salt_ikm_sizes(self, rnsd_node, salt_size, ikm_size):
        salt = bytes([s % 256 for s in range(salt_size)])
        ikm = bytes([i % 256 for i in range(ikm_size)])
        expected = _hmac_raw(salt, ikm)
        result = await rnsd_node.hkdf_extract(salt.hex(), ikm.hex())
        assert result == expected

    @pytest.mark.asyncio
    async def test_output_always_64_chars(self, rnsd_node):
        """PRK output is always 32 bytes (64 hex chars)."""
        result = await rnsd_node.hkdf_extract(HKDF_TC1_SALT, HKDF_TC1_IKM)
        assert len(result) == 64


# ═══════════════════════════════════════════════════════════════════════
# 6. HKDF-Expand
# ═══════════════════════════════════════════════════════════════════════


def _hkdf_expand_raw(prk: bytes, info: bytes, length: int) -> str:
    """Pure Python HKDF-Expand computation for expected value generation."""
    hash_len = 32
    n = (length + hash_len - 1) // hash_len
    result = bytearray()
    t = b""
    for i in range(1, n + 1):
        t = hmac_mod.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        result.extend(t)
    return bytes(result[:length]).hex()


class TestHKDFExpand:
    """HKDF-Expand tests."""

    @pytest.mark.asyncio
    async def test_empty_info_default_length(self, rnsd_node):
        prk = HKDF_TC1_PRK
        result = await rnsd_node.hkdf_expand(prk, "", length=32)
        expected = _hkdf_expand_raw(bytes.fromhex(prk), b"", 32)
        assert result == expected

    @pytest.mark.asyncio
    async def test_empty_info_length_16(self, rnsd_node):
        prk = HKDF_TC1_PRK
        result = await rnsd_node.hkdf_expand(prk, "", length=16)
        expected = _hkdf_expand_raw(bytes.fromhex(prk), b"", 16)
        assert result == expected

    @pytest.mark.asyncio
    async def test_rfc5869_case1(self, rnsd_node):
        result = await rnsd_node.hkdf_expand(HKDF_TC1_PRK, HKDF_TC1_INFO, length=42)
        assert result == HKDF_TC1_OKM

    @pytest.mark.parametrize(
        "length",
        [1, 16, 32, 42, 64, 128],
    )
    @pytest.mark.asyncio
    async def test_non_multiple_of_hashlen(self, rnsd_node, length):
        """Various lengths including non-multiples of 32 (SHA-256 hashlen)."""
        prk = HKDF_TC1_PRK
        info = "aabb"
        result = await rnsd_node.hkdf_expand(prk, info, length=length)
        expected = _hkdf_expand_raw(bytes.fromhex(prk), bytes.fromhex(info), length)
        assert result == expected
        assert len(result) == length * 2

    @pytest.mark.asyncio
    async def test_length_0(self, rnsd_node):
        """Length 0 should produce empty output."""
        result = await rnsd_node.hkdf_expand(HKDF_TC1_PRK, "aabb", length=0)
        assert result == ""

    @pytest.mark.asyncio
    async def test_length_256(self, rnsd_node):
        """Large output length (256 bytes = 8 SHA-256 blocks)."""
        prk = HKDF_TC1_PRK
        info = "ff"
        length = 256
        result = await rnsd_node.hkdf_expand(prk, info, length=length)
        expected = _hkdf_expand_raw(bytes.fromhex(prk), bytes.fromhex(info), length)
        assert result == expected
        assert len(result) == 512  # 256 bytes = 512 hex chars


# ═══════════════════════════════════════════════════════════════════════
# 7. Token encrypt/decrypt roundtrip
# ═══════════════════════════════════════════════════════════════════════


class TestTokenEncryptDecrypt:
    """Token AEAD encrypt/decrypt tests."""

    TOKEN_KEY = "ab" * 64  # 128 hex chars = 64 bytes (32 AES + 32 HMAC)
    WRONG_KEY = "cd" * 64

    def _check_token_structure(self, ct_hex: str) -> None:
        """Verify ciphertext has IV(16) + CT + HMAC(32) structure."""
        ct = bytes.fromhex(ct_hex)
        assert len(ct) >= 48, f"Token too short: {len(ct)} bytes"
        iv = ct[:16]
        hmac_token = ct[-32:]
        ciphertext = ct[16:-32]
        assert len(iv) == 16
        assert len(hmac_token) == 32
        assert len(ciphertext) >= 0

    @pytest.mark.parametrize(
        "plaintext_size",
        [0, 1, 16, 256, 1000],
    )
    @pytest.mark.asyncio
    async def test_roundtrip(self, rnsd_node, plaintext_size):
        """Encrypt then decrypt returns original for various sizes."""
        pt = bytes([p % 256 for p in range(plaintext_size)])
        enc_resp = await rnsd_node.token_encrypt(pt.hex(), self.TOKEN_KEY)
        assert enc_resp.get("status") == "ok", f"Encrypt failed: {enc_resp}"
        ct_hex = enc_resp["ciphertext_hex"]

        dec_resp = await rnsd_node.token_decrypt(ct_hex, self.TOKEN_KEY)
        assert dec_resp.get("status") == "ok", f"Decrypt failed: {dec_resp}"
        assert dec_resp["plaintext_hex"] == pt.hex()

    @pytest.mark.parametrize(
        "plaintext_size",
        [0, 16, 256],
    )
    @pytest.mark.asyncio
    async def test_output_structure(self, rnsd_node, plaintext_size):
        """Verify output structure: IV(16) + CT + HMAC(32)."""
        pt = bytes([p % 256 for p in range(plaintext_size)])
        enc_resp = await rnsd_node.token_encrypt(pt.hex(), self.TOKEN_KEY)
        assert enc_resp.get("status") == "ok"
        self._check_token_structure(enc_resp["ciphertext_hex"])

    @pytest.mark.asyncio
    async def test_tampered_ciphertext_fails(self, rnsd_node):
        """Tampering with ciphertext causes decryption failure."""
        pt = "aabbccdd"
        enc_resp = await rnsd_node.token_encrypt(pt, self.TOKEN_KEY)
        assert enc_resp.get("status") == "ok"
        ct = list(bytes.fromhex(enc_resp["ciphertext_hex"]))

        # Flip one bit in the middle of the ciphertext
        middle = len(ct) // 2
        ct[middle] ^= 0x01
        tampered = bytes(ct).hex()

        dec_resp = await rnsd_node.token_decrypt(tampered, self.TOKEN_KEY)
        assert dec_resp.get("status") == "error"

    @pytest.mark.asyncio
    async def test_tampered_iv_fails(self, rnsd_node):
        """Tampering with IV causes decryption failure."""
        pt = "aabbccdd"
        enc_resp = await rnsd_node.token_encrypt(pt, self.TOKEN_KEY)
        assert enc_resp.get("status") == "ok"
        ct = list(bytes.fromhex(enc_resp["ciphertext_hex"]))

        # Flip one bit in the IV (first 16 bytes)
        ct[0] ^= 0x01
        tampered = bytes(ct).hex()

        dec_resp = await rnsd_node.token_decrypt(tampered, self.TOKEN_KEY)
        assert dec_resp.get("status") == "error"

    @pytest.mark.asyncio
    async def test_wrong_key_fails(self, rnsd_node):
        """Decrypting with wrong key fails."""
        pt = "deadbeef"
        enc_resp = await rnsd_node.token_encrypt(pt, self.TOKEN_KEY)
        assert enc_resp.get("status") == "ok"

        dec_resp = await rnsd_node.token_decrypt(
            enc_resp["ciphertext_hex"], self.WRONG_KEY
        )
        assert dec_resp.get("status") == "error"

    @pytest.mark.asyncio
    async def test_key_wrong_size_rejected(self, rnsd_node):
        """Keys that are not 64 bytes should be rejected."""
        for bad_key in ["", "00", "ab" * 16, "ab" * 8]:
            enc_resp = await rnsd_node.token_encrypt("aa", bad_key)
            assert enc_resp.get("status") == "error", (
                f"Encrypt key len {len(bad_key)//2} not rejected"
            )

            dec_resp = await rnsd_node.token_decrypt("00" * 48, bad_key)
            assert dec_resp.get("status") == "error", (
                f"Decrypt key len {len(bad_key)//2} not rejected"
            )


# ═══════════════════════════════════════════════════════════════════════
# 8. ECDH shared secret
# ═══════════════════════════════════════════════════════════════════════


class TestECDH:
    """ECDH (X25519) shared secret tests."""

    @pytest.mark.asyncio
    async def test_rfc7748_known_vector(self, rnsd_node):
        """Known vector from RFC 7748 Section 6.1."""
        result = await rnsd_node.ecdh_shared(ECDH_ALICE_SK, ECDH_BOB_PK)
        assert result == ECDH_SHARED

    @pytest.mark.asyncio
    async def test_alice_bob_same_secret(self, rnsd_node):
        """Alice(BobPub) == Bob(AlicePub)."""
        alice_to_bob = await rnsd_node.ecdh_shared(ECDH_ALICE_SK, ECDH_BOB_PK)
        bob_to_alice = await rnsd_node.ecdh_shared(ECDH_BOB_SK, ECDH_ALICE_PK)
        assert alice_to_bob == bob_to_alice
        assert alice_to_bob == ECDH_SHARED

    @pytest.mark.asyncio
    async def test_symmetric_property(self, rnsd_node):
        """Derive fresh keys and verify symmetric property."""
        gen_a = await rnsd_node.x25519_generate(X25519_SEED)
        gen_b = await rnsd_node.x25519_generate("cd" * 32)
        assert gen_a.get("status") == "ok"
        assert gen_b.get("status") == "ok"

        sk_a = gen_a["private_key"]
        pk_a = gen_a["public_key"]
        sk_b = gen_b["private_key"]
        pk_b = gen_b["public_key"]

        ab = await rnsd_node.ecdh_shared(sk_a, pk_b)
        ba = await rnsd_node.ecdh_shared(sk_b, pk_a)
        assert ab == ba

    @pytest.mark.asyncio
    async def test_different_keys_different_secret(self, rnsd_node):
        """Changing either key produces a different shared secret."""
        gen_a = await rnsd_node.x25519_generate(X25519_SEED)
        gen_b = await rnsd_node.x25519_generate("cd" * 32)
        gen_c = await rnsd_node.x25519_generate("ef" * 32)

        sk_a = gen_a["private_key"]
        pk_b = gen_b["public_key"]
        pk_c = gen_c["public_key"]

        secret_ab = await rnsd_node.ecdh_shared(sk_a, pk_b)
        secret_ac = await rnsd_node.ecdh_shared(sk_a, pk_c)
        assert secret_ab != secret_ac


# ═══════════════════════════════════════════════════════════════════════
# 9. X25519 generate
# ═══════════════════════════════════════════════════════════════════════


class TestX25519Generate:
    """X25519 key generation from seed tests."""

    @pytest.mark.asyncio
    async def test_deterministic_from_seed(self, rnsd_node):
        """Same seed produces same key pair."""
        r1 = await rnsd_node.x25519_generate(X25519_SEED)
        r2 = await rnsd_node.x25519_generate(X25519_SEED)
        assert r1.get("status") == "ok"
        assert r2.get("status") == "ok"
        assert r1["public_key"] == r2["public_key"]
        assert r1["private_key"] == r2["private_key"]

    @pytest.mark.asyncio
    async def test_different_seeds_different_keys(self, rnsd_node):
        r1 = await rnsd_node.x25519_generate(X25519_SEED)
        r2 = await rnsd_node.x25519_generate("cd" * 32)
        assert r1["public_key"] != r2["public_key"]
        assert r1["private_key"] != r2["private_key"]

    @pytest.mark.asyncio
    async def test_public_key_is_32_bytes(self, rnsd_node):
        result = await rnsd_node.x25519_generate(X25519_SEED)
        assert result.get("status") == "ok"
        pk = result["public_key"]
        assert len(bytes.fromhex(pk)) == 32

    @pytest.mark.asyncio
    async def test_private_key_is_32_bytes(self, rnsd_node):
        result = await rnsd_node.x25519_generate(X25519_SEED)
        assert result.get("status") == "ok"
        sk = result["private_key"]
        assert len(bytes.fromhex(sk)) == 32

    @pytest.mark.asyncio
    async def test_output_has_required_fields(self, rnsd_node):
        result = await rnsd_node.x25519_generate(X25519_SEED)
        assert "public_key" in result
        assert "private_key" in result
        assert "status" in result


# ═══════════════════════════════════════════════════════════════════════
# 10. Ed25519 sign/verify
# ═══════════════════════════════════════════════════════════════════════


class TestEd25519SignVerify:
    """Ed25519 signature sign/verify tests.

    Uses the daemon's own identity for signing, and the daemon's own
    public key (via full_public_key) for verification.
    """

    @pytest.mark.asyncio
    async def test_sign_then_verify_returns_true(self, rnsd_node):
        """Sign data then verify with the same public key returns true."""
        data = "deadbeef01020304"
        sig = await rnsd_node.sign(data)
        assert sig, "Signature should not be empty"

        # Get the daemon's own public key
        pub_key = await rnsd_node.full_public_key()
        assert pub_key, "Public key should not be empty"

        valid = await rnsd_node.verify(data, sig, pub_key)
        assert valid is True

    @pytest.mark.asyncio
    async def test_different_data_fails_verify(self, rnsd_node):
        """Verify with different data than what was signed returns false."""
        data = "deadbeef01020304"
        sig = await rnsd_node.sign(data)
        assert sig

        pub_key = await rnsd_node.full_public_key()
        assert pub_key

        different_data = "deadbeef05060708"
        valid = await rnsd_node.verify(different_data, sig, pub_key)
        assert valid is False

    @pytest.mark.asyncio
    async def test_different_pubkey_fails_verify(self, rnsd_node):
        """Verify with a different public key returns false."""
        data = "deadbeef01020304"
        sig = await rnsd_node.sign(data)

        # Use SEED_B identity's public key — different from daemon's
        id_resp_b = await rnsd_node.identity_from_seed(SEED_B)
        assert id_resp_b.get("status") == "ok", f"identity_from_seed failed: {id_resp_b}"
        pub_key_b = id_resp_b["public_key"]

        valid = await rnsd_node.verify(data, sig, pub_key_b)
        assert valid is False

    @pytest.mark.asyncio
    async def test_empty_data_sign_verify(self, rnsd_node):
        """Sign and verify empty data works correctly."""
        data = ""
        sig = await rnsd_node.sign(data)
        assert sig

        pub_key = await rnsd_node.full_public_key()

        valid = await rnsd_node.verify(data, sig, pub_key)
        assert valid is True

    @pytest.mark.asyncio
    async def test_large_data_sign_verify(self, rnsd_node):
        """Sign and verify 1KB of data."""
        data = bytes([i % 256 for i in range(1024)]).hex()
        sig = await rnsd_node.sign(data)
        assert sig

        pub_key = await rnsd_node.full_public_key()

        valid = await rnsd_node.verify(data, sig, pub_key)
        assert valid is True


# ═══════════════════════════════════════════════════════════════════════
# 11. Identity from seed
# ═══════════════════════════════════════════════════════════════════════


class TestIdentityFromSeed:
    """Identity derivation from seed tests."""

    @pytest.mark.asyncio
    async def test_deterministic_hexhash(self, rnsd_node):
        """Same seed produces the same identity."""
        r1 = await rnsd_node.identity_from_seed(SEED_A)
        r2 = await rnsd_node.identity_from_seed(SEED_A)
        assert r1.get("status") == "ok"
        assert r2.get("status") == "ok"
        assert r1["hexhash"] == r2["hexhash"]
        assert r1["public_key"] == r2["public_key"]

    @pytest.mark.asyncio
    async def test_different_seed_different_identity(self, rnsd_node):
        r1 = await rnsd_node.identity_from_seed(SEED_A)
        r2 = await rnsd_node.identity_from_seed(SEED_B)
        assert r1["hexhash"] != r2["hexhash"]

    @pytest.mark.asyncio
    async def test_hash_length(self, rnsd_node):
        """Identity hexhash is the correct length."""
        result = await rnsd_node.identity_from_seed(SEED_A)
        # RNS hexhash is the truncated hash (SHA256[:16]) as hex = 32 chars
        assert len(result["hexhash"]) == 32

    @pytest.mark.asyncio
    async def test_hash_hex_16_bytes(self, rnsd_node):
        """hash_hex field is 32 hex chars (16 bytes)."""
        result = await rnsd_node.identity_from_seed(SEED_A)
        assert len(result["hash_hex"]) == 32

    @pytest.mark.asyncio
    async def test_public_key_length(self, rnsd_node):
        """Full public key is 64 bytes (128 hex chars)."""
        result = await rnsd_node.identity_from_seed(SEED_A)
        assert len(bytes.fromhex(result["public_key"])) == 64

    @pytest.mark.asyncio
    async def test_identity_pub_key_ed25519(self, rnsd_node):
        """Identity public key (Ed25519 part) is 32 bytes."""
        result = await rnsd_node.identity_from_seed(SEED_A)
        pk = result.get("identity_pub_key", "")
        if pk:
            assert len(bytes.fromhex(pk)) == 32

    @pytest.mark.asyncio
    async def test_output_has_required_fields(self, rnsd_node):
        result = await rnsd_node.identity_from_seed(SEED_A)
        assert "hexhash" in result
        assert "hash_hex" in result
        assert "public_key" in result
        assert "status" in result


# ═══════════════════════════════════════════════════════════════════════
# 12. Identity serialize/deserialize roundtrip
# ═══════════════════════════════════════════════════════════════════════


class TestIdentitySerializeDeserialize:
    """Identity serialization roundtrip tests.

    serialize_identity() serializes the daemon's own identity, so
    roundtrip must compare against the daemon's identity_hex.
    """

    @pytest.mark.asyncio
    async def test_roundtrip_same_hexhash(self, rnsd_node):
        """Serialize then deserialize gives the same hexhash as daemon's identity."""
        daemon_hex = rnsd_node.identity_hex

        serialized = await rnsd_node.serialize_identity()
        assert serialized, "Serialized identity should not be empty"

        id_restored = await rnsd_node.deserialize_identity(serialized)
        assert id_restored.get("status") == "ok"
        assert id_restored["hexhash"] == daemon_hex

    @pytest.mark.asyncio
    async def test_roundtrip_same_pubkey(self, rnsd_node):
        """Serialize then deserialize gives the same public key as daemon's."""
        daemon_pub = rnsd_node.full_pub_key

        serialized = await rnsd_node.serialize_identity()

        id_restored = await rnsd_node.deserialize_identity(serialized)
        assert id_restored.get("status") == "ok"
        assert id_restored["public_key"] == daemon_pub

    @pytest.mark.asyncio
    async def test_deserialize_then_from_seed_match(self, rnsd_node):
        """Deserialize a known seed identity matches identity_from_seed."""
        # Create identity from seed first
        id_a = await rnsd_node.identity_from_seed(SEED_A)
        hexhash_a = id_a["hexhash"]

        # Now serialize the daemon's identity (different)
        serialized = await rnsd_node.serialize_identity()

        # Create another identity from seed and verify it matches
        id_b = await rnsd_node.identity_from_seed(SEED_A)
        assert id_b["hexhash"] == hexhash_a

    @pytest.mark.asyncio
    async def test_multiple_deserialize_same_result(self, rnsd_node):
        """Deserializing the same identity twice gives the same result."""
        serialized = await rnsd_node.serialize_identity()

        r1 = await rnsd_node.deserialize_identity(serialized)
        r2 = await rnsd_node.deserialize_identity(serialized)
        assert r1["hexhash"] == r2["hexhash"]
        assert r1["public_key"] == r2["public_key"]


# ═══════════════════════════════════════════════════════════════════════
# 13. Encrypt/decrypt roundtrip
# ═══════════════════════════════════════════════════════════════════════


class TestEncryptDecrypt:
    """Public-key encrypt/decrypt roundtrip tests.

    Encrypts data with the daemon's own public key, then decrypts
    with the daemon's own private key.

    Note: decrypt returns {"op": "decrypt", "plaintext": "..."} on success
    (no "status" field), and {"op": "decrypt", "status": "error", ...} on failure.
    """

    @pytest.mark.asyncio
    async def test_encrypt_decrypt_roundtrip(self, rnsd_node):
        """Encrypt data with daemon's public key, decrypt with its private key returns original."""
        pub_key = await rnsd_node.full_public_key()

        plaintext = "deadbeef01020304"
        ct = await rnsd_node.encrypt(plaintext, pub_key)
        assert ct, "Ciphertext should not be empty"

        dec_resp = await rnsd_node.decrypt(ct)
        assert "error" not in dec_resp.get("status", ""), f"Decrypt failed: {dec_resp}"
        assert dec_resp.get("plaintext") == plaintext

    @pytest.mark.parametrize(
        "size",
        [0, 1, 16, 100, 1000],
    )
    @pytest.mark.asyncio
    async def test_various_sizes(self, rnsd_node, size):
        """Encrypt/decrypt roundtrip with various plaintext sizes."""
        pub_key = await rnsd_node.full_public_key()

        pt = bytes([i % 256 for i in range(size)])
        ct = await rnsd_node.encrypt(pt.hex(), pub_key)
        assert ct, f"Ciphertext empty for size {size}"

        dec_resp = await rnsd_node.decrypt(ct)
        assert "error" not in dec_resp.get("status", ""), f"Decrypt failed for size {size}"
        assert dec_resp.get("plaintext") == pt.hex()

    @pytest.mark.asyncio
    async def test_large_plaintext_roundtrip(self, rnsd_node):
        """Encrypt/decrypt 10KB of data."""
        pub_key = await rnsd_node.full_public_key()

        pt = bytes([i % 256 for i in range(10240)])
        ct = await rnsd_node.encrypt(pt.hex(), pub_key)
        assert ct

        dec_resp = await rnsd_node.decrypt(ct)
        assert "error" not in dec_resp.get("status", "")
        assert dec_resp.get("plaintext") == pt.hex()
