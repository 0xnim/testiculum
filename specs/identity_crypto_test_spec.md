# Reticulum Identity & Cryptography — Complete Test Specification

> **Project:** testiculum (Reticulum Compliance Test Framework)
> **Protocol:** RTCP (JSON-line over stdin/stdout)
> **Scope:** RNS Identity and Cryptography modules
> **Date:** 2026-05-20

---

## Table of Contents

1. [Module Inventory](#1-module-inventory)
2. [Identity Module (`Identity.py`)](#2-identity-module)
3. [Cryptography Package (`__init__.py`)](#3-cryptography-package)
4. [X25519 Key Exchange (`X25519.py`)](#4-x25519-key-exchange)
5. [Ed25519 Signatures (`Ed25519.py`)](#5-ed25519-signatures)
6. [Pure25519 Low-Level (`pure25519/*`)](#6-pure25519-low-level)
7. [AES-128-CBC (`aes/aes128.py`)](#7-aes-128-cbc)
8. [AES-256-CBC (`aes/aes256.py`)](#8-aes-256-cbc)
9. [AES Wrappers (`AES.py`)](#9-aes-wrappers)
10. [Token AEAD (`Token.py`)](#10-token-aead)
11. [HKDF Derivation (`HKDF.py`)](#11-hkdf-derivation)
12. [HMAC (`HMAC.py`)](#12-hmac)
13. [PKCS7 Padding (`PKCS7.py`)](#13-pkcs7-padding)
14. [Hashes (`Hashes.py`, `SHA256.py`, `SHA512.py`)](#14-hashes)
15. [Provider Selection (`Provider.py`)](#15-provider-selection)
16. [PyCA Proxies (`Proxies.py`)](#16-pyca-proxies)
17. [Proposed RTCP Opcodes](#17-proposed-rtcp-opcodes)
18. [Complete Test Case Matrix](#18-complete-test-case-matrix)

---

## 1. Module Inventory

| # | File | Role |
|---|------|------|
| 1 | `Identity.py` | High-level identity management, encryption, decryption, signing, announce validation, ratchet support |
| 2 | `Cryptography/__init__.py` | Package init; selects provider (internal vs PyCA) |
| 3 | `Cryptography/X25519.py` | X25519 ECDH with constant-time timing defense |
| 4 | `Cryptography/Ed25519.py` | Ed25519 sign/verify using pure25519 |
| 5 | `Cryptography/pure25519/eddsa.py` | Ed25519 math: publickey, signature, checkvalid |
| 6 | `Cryptography/pure25519/ed25519_oop.py` | Ed25519 OOP wrappers (SigningKey, VerifyingKey) |
| 7 | `Cryptography/pure25519/basic.py` | Ed25519 group arithmetic (elements, scalars, curve ops) |
| 8 | `Cryptography/pure25519/_ed25519.py` | Adapter wrapping eddsa for OOP layer |
| 9 | `Cryptography/pure25519/__init__.py` | Empty init |
| 10 | `Cryptography/aes/aes128.py` | AES-128 ECB/CBC implementation |
| 11 | `Cryptography/aes/aes256.py` | AES-256 ECB/CBC implementation |
| 12 | `Cryptography/AES.py` | AES-128-CBC and AES-256-CBC wrappers (provider-aware) |
| 13 | `Cryptography/Token.py` | Fernet-like AEAD token (Encrypt-then-MAC) |
| 14 | `Cryptography/HKDF.py` | HKDF (RFC 5869) using HMAC-SHA256 |
| 15 | `Cryptography/HMAC.py` | RFC 2104 HMAC (modified Python stdlib implementation) |
| 16 | `Cryptography/PKCS7.py` | PKCS#7 padding/unpadding |
| 17 | `Cryptography/Hashes.py` | SHA-256/SHA-512 dispatch, file hashing |
| 18 | `Cryptography/SHA256.py` | Pure-Python SHA-256 implementation |
| 19 | `Cryptography/SHA512.py` | Pure-Python SHA-512 implementation |
| 20 | `Cryptography/Provider.py` | Crypto backend selection (internal vs PyCA) |
| 21 | `Cryptography/Proxies.py` | PyCA cryptography proxy classes for uniform API |

---

## 2. Identity Module (`Identity.py`)

### 2.1 Public Classes

**`class Identity`** — Main identity class

#### Constructor
- `__init__(self, create_keys=True)` — Initializes all key slots to `None`. If `create_keys=True`, calls `create_keys()`.

**State machine:** After `__init__`, identity is in one of:
- **Empty state**: `create_keys=False`, all key slots `None`
- **Full state**: `create_keys=True`, all key slots populated
- **Public-only state**: After `load_public_key()` — only `pub`, `pub_bytes`, `sig_pub`, `sig_pub_bytes`, `hash`, `hexhash` set
- **Private-loaded state**: After `load_private_key()` or `from_bytes()` — all key slots set

#### Class Constants
| Constant | Value | Meaning |
|----------|-------|---------|
| `CURVE` | `"Curve25519"` | ECDH curve label |
| `KEYSIZE` | `512` (bits) | Full key = 256-bit X25519 + 256-bit Ed25519 |
| `RATCHETSIZE` | `256` (bits) | Ratchet key size |
| `RATCHET_EXPIRY` | `2592000` (30 days) | Ratchet expiry in seconds |
| `TOKEN_OVERHEAD` | 48 bytes | From `Token.TOKEN_OVERHEAD` |
| `AES128_BLOCKSIZE` | 16 | AES block size |
| `AES256_BLOCKSIZE` | 16 | AES block size |
| `HASHLENGTH` | 256 bits | |
| `SIGLENGTH` | 512 bits | Same as KEYSIZE |
| `NAME_HASH_LENGTH` | 80 bits (10 bytes) | Hash used in announce destination computation |
| `TRUNCATED_HASHLENGTH` | from Reticulum config | Configurable truncated hash length |
| `DERIVED_KEY_LENGTH` | 64 bytes (512 bits) | HKDF output length for current protocol |
| `DERIVED_KEY_LENGTH_LEGACY` | 32 bytes (256 bits) | Legacy HKDF output length |

#### Static Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `remember` | `(packet_hash, destination_hash, public_key, app_data=None)` | Store a known destination in memory. Validates `public_key` length == `KEYSIZE//8` (64 bytes). Raises `TypeError` if invalid. Stores `[time.time(), packet_hash, public_key, app_data, 0]`. Thread-safe via `known_destinations_lock`. |
| `recall` | `(target_hash, from_identity_hash=False, _no_use=False)` | Lookup identity by destination hash or identity hash. Searches `known_destinations` dict, then `RNS.Transport.destinations`. Returns `Identity(create_keys=False)` with public key loaded, or `None`. |
| `recall_app_data` | `(destination_hash, _no_use=False)` | Return `app_data` bytes for a destination hash, or `None`. |
| `save_known_destinations` | `(background=False, recombine=True)` | Serialize `known_destinations` dict to disk via msgpack. Handles concurrent save via `saving_known_destinations` flag with 5s timeout. Recombines with on-disk data if `recombine=True`. |
| `load_known_destinations` | `()` | Load `known_destinations` from disk. Validates hash length. Backfills version-4 field. |
| `full_hash` | `(data)` | SHA-256 hash of data (via `RNS.Cryptography.sha256`). |
| `truncated_hash` | `(data)` | First `TRUNCATED_HASHLENGTH//8` bytes of `full_hash(data)`. |
| `get_random_hash` | `()` | `truncated_hash(os.urandom(32))`. |
| `current_ratchet_id` | `(destination_hash)` | Get ratchet ID for destination, or `None`. |
| `get_ratchet` | `(destination_hash)` | Get ratchet private key bytes for destination. Falls back to disk if not in memory. Validates expiry and size. |
| `validate_announce` | `(packet, only_validate_signature=False)` | **Core announce validation.** Parses announce packet data (public key, name hash, random hash, ratchet, signature, app data). Validates: (1) signature, (2) destination hash matches expected, (3) public key unchanged if already known. Rejects blackholed identities. Stores ratchet if present. Returns `True`/`False`. |

#### Instance Methods

| Method | Signature | Description |
|--------|-----------|-------------|
| `create_keys` | `()` | Generates X25519 + Ed25519 keypair, derives public keys, updates hashes. |
| `get_private_key` | `()` | Returns `prv_bytes + sig_prv_bytes` (64 bytes) or `None`. |
| `get_public_key` | `()` | Returns `pub_bytes + sig_pub_bytes` (64 bytes) or `None`. |
| `load_private_key` | `(prv_bytes)` | Splits 64 bytes into X25519 (first 32) and Ed25519 (last 32) private keys. Derives public keys. Updates hashes. |
| `load_public_key` | `(pub_bytes)` | Splits 64 bytes into X25519 (first 32) and Ed25519 (last 32) public keys. Updates hashes. |
| `update_hashes` | `()` | Sets `self.hash = truncated_hash(get_public_key())`, `self.hexhash = hash.hex()`. |
| `load` | `(path)` | Read file, call `load_private_key`. |
| `to_file` | `(path)` | Write `get_private_key()` to file. |
| `pub_to_file` | `(path)` | Write `get_public_key()` to file. |
| `from_bytes` | `(prv_bytes)` | Static. Create identity from private key bytes. |
| `from_file` | `(path)` | Static. Create identity from file. |
| `get_salt` | `()` | Returns `self.hash` (used as HKDF salt). |
| `get_context` | `()` | Returns `None` (used as HKDF context). |
| `encrypt` | `(plaintext, ratchet=None)` | **ECDH+AEAD encryption.** Generates ephemeral X25519 keypair. If `ratchet` provided, uses ratchet as target public key; otherwise uses `self.pub`. Computes shared key via ECDH, derives key via HKDF(salt=identity_hash, context=None), encrypts with Token AEAD. Returns `ephemeral_pub_bytes + ciphertext`. |
| `decrypt` | `(ciphertext_token, ratchets=None, enforce_ratchets=False, ratchet_id_receiver=None)` | **ECDH+AEAD decryption.** If `ratchets` list provided, tries each ratchet private key first. If `enforce_ratchets=True` and no ratchet succeeds, returns `None`. Falls back to own private key. Returns plaintext or `None`. |
| `sign` | `(message)` | Ed25519 signature. Returns 64-byte signature. |
| `validate` | `(signature, message)` | Ed25519 verification. Returns `True`/`False`. |
| `prove` | `(packet, destination=None)` | Sign packet hash, send as PROOF packet. |

#### Static Storage Lifecycle

```
known_destinations (dict):
  key: destination_hash (bytes)
  value: [timestamp, packet_hash, public_key, app_data, last_use_flag]
    last_use_flag: -1=retained, 0=never_used, >0=last_use_timestamp
```

State transitions:
1. `remember()` → adds entry with flag=0 (never used)
2. `_used_destination_data()` → sets flag to `time.time()` (was used)
3. `_retain_destination_data()` → sets flag to -1 (retained)
4. `_unretain_destination_data()` → sets flag to `time.time()` (was used)
5. `clean_known_destinations()` → removes stale entries (no path + unused for timeout, or no path + never used + announce expired)

```
known_ratchets (dict):
  key: destination_hash (bytes)
  value: ratchet_private_bytes (32 bytes)
```

State transitions:
1. `_remember_ratchet()` → stores in memory + persists to disk
2. `get_ratchet()` → loads from disk if not in memory, checks expiry
3. `_clean_ratchets()` → removes expired/corrupted/unknown ratchets from disk

### 2.2 Edge Cases & Failure Modes

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| E-1 | Invalid public key size in `remember()` | `len(public_key) != 64` | `TypeError` raised |
| E-2 | `encrypt()` with no public key | `self.pub is None` | `KeyError` raised |
| E-3 | `decrypt()` with no private key | `self.prv is None` | `KeyError` raised |
| E-4 | `sign()` with no signing private key | `self.sig_prv is None` | `KeyError` raised |
| E-5 | `validate()` with no public key | `self.pub is None` | `KeyError` raised |
| E-6 | Announce with invalid signature | Signature doesn't match | Returns `False`, logs "Invalid signature" |
| E-7 | Announce with destination hash mismatch | `destination_hash != expected_hash` | Returns `False`, logs "Destination mismatch" |
| E-8 | Announce from blackholed identity | Identity in blackhole list | Returns `False` |
| E-9 | Announce with public key collision | Different key for same destination hash | Returns `False`, logs critical |
| E-10 | `decrypt()` with invalid ciphertext token | Token too short or HMAC invalid | Returns `None` |
| E-11 | `save_known_destinations()` concurrent save timeout | Previous save takes >5s | Returns `False`, logs error |
| E-12 | Corrupted ratchet data on disk | Unpack fails | File removed, logs error |
| E-13 | Expired ratchet | `now > received + RATCHET_EXPIRY` | Returns `None` |
| E-14 | Ratchet from disk with wrong size | `len(ratchet) != 32` | Returns `None` |
| E-15 | `decrypt()` with enforce_ratchets but no ratchet matches | All ratchets fail | Returns `None`, logs |
| E-16 | `decrypt()` token too short | `len(token) <= 32` (key size half) | Returns `None`, logs |
| E-17 | `to_file()` fails | File write exception | Returns `False`, logs error |
| E-18 | `load()` fails | File read exception | Returns `False`, logs error |

### 2.3 Invariants

- `Identity.KEYSIZE` = 512 bits → public/private key concatenation is always 64 bytes
- `Identity.RATCHETSIZE` = 256 bits → ratchet key is always 32 bytes
- `Identity.hash` = `truncated_hash(pub_bytes + sig_pub_bytes)` = `truncated_hash(get_public_key())`
- After `create_keys()` or `load_private_key()`: all 8 key slots are populated
- Announce signed_data = `destination_hash + public_key + name_hash + random_hash + ratchet + app_data`
- `DERIVED_KEY_LENGTH` = 64 bytes for current protocol, 32 for legacy

---

## 3. Cryptography Package (`__init__.py`)

### 3.1 Public API

Re-exports:
- `sha256` → from `Hashes.py`
- `sha512` → from `Hashes.py`
- `hkdf` → from `HKDF.py`
- `PKCS7` → from `PKCS7.py`
- `Token` → from `Token.py`
- `backend` → from `Provider.py`
- Conditional on provider:
  - `PROVIDER_INTERNAL`: `X25519PrivateKey`, `X25519PublicKey`, `Ed25519PrivateKey`, `Ed25519PublicKey` from `X25519.py`/`Ed25519.py`
  - `PROVIDER_PYCA`: Proxy classes from `Proxies.py`

### 3.2 Edge Cases

- The module auto-detects provider at import time
- The same `hkdf`, `PKCS7`, `Token`, `sha256`, `sha512` functions are used regardless of provider
- The key classes (`X25519*`, `Ed25519*`) are *different types* depending on provider → tests must verify both provider paths

---

## 4. X25519 Key Exchange (`X25519.py`)

### 4.1 Public Classes & Functions

**`curve25519(base_point_raw, secret_raw)`** — Raise base point to secret power. Applies `_fix_base_point` and `_fix_secret` before scalar mult.

**`curve25519_base(secret_raw)`** — Raise generator (9) to secret power.

**`class X25519PrivateKey`**
| Method | Description |
|--------|-------------|
| `generate()` | `from_private_bytes(os.urandom(32))` |
| `from_private_bytes(data)` | Unpack + `_fix_secret` clamping |
| `private_bytes()` | Pack to 32 bytes |
| `public_key()` | Derive public key via `curve25519_base` |
| `exchange(peer_public_key)` | **ECDH key exchange.** Accepts `X25519PublicKey` or raw bytes. Constant-time timing defense with `MIN_EXEC_TIME=2ms`, `MAX_EXEC_TIME=500ms`, `DELAY_WINDOW=10s`. Tracks `T_MAX` per window. |

**`class X25519PublicKey`**
| Method | Description |
|--------|-------------|
| `from_public_bytes(data)` | Unpack number |
| `public_bytes()` | Pack to 32 bytes |

### 4.2 Internal Functions

| Function | Description |
|----------|-------------|
| `_point_add(point_n, point_m, point_diff)` | Add two projective points given their difference |
| `_point_double(point_n)` | Double a projective point |
| `_const_time_swap(a, b, swap)` | Constant-time conditional swap |
| `_raw_curve25519(base, n)` | Montgomery ladder scalar multiplication |
| `_unpack_number(s)` | Little-endian 32-byte → int. Raises `ValueError` if not 32 bytes. |
| `_pack_number(n)` | Int → 32-byte little-endian |
| `_fix_secret(n)` | Clears bottom 3 bits, clears top bit, sets second-top bit |
| `_fix_base_point(n)` | Clears bit 255 |

### 4.3 Timing Attack Defense State Machine

```
T_CLEAR = None initially
T_MAX = 0 initially

On each exchange():
  1. Measure duration
  2. If T_CLEAR expired (now > T_CLEAR + DELAY_WINDOW):
     Reset T_CLEAR = now + DELAY_WINDOW, T_MAX = 0
  3. If duration < MIN_EXEC_TIME (2ms) OR duration < T_MAX:
     Sleep(target - now) where target = start + T_MAX (capped to [MIN_EXEC_TIME, MAX_EXEC_TIME])
  4. If duration > T_MAX:
     Update T_MAX = duration
```

### 4.4 Edge Cases & Failure Modes

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| X-1 | `_unpack_number` with wrong length | `len(s) != 32` | `ValueError` |
| X-2 | `exchange()` with raw bytes | Not `X25519PublicKey` | Auto-converts via `from_public_bytes` |
| X-3 | Secret key with all zeros | After `_fix_secret` → clamped | Produces valid but fixed-point output |
| X-4 | Public key with high bit set | Bit 255 set | Cleared by `_fix_base_point` |
| X-5 | Very fast exchange (<2ms) | Timing attack | Sleep padded to at least MIN_EXEC_TIME |
| X-6 | Very slow exchange (>500ms) | Timing attack | Capped at MAX_EXEC_TIME |

### 4.5 Invariants

- Private key always clamped via `_fix_secret` on creation
- Public key exchange always uses `_fix_base_point` on peer's key
- `exchange()` is commutative: `alice.exchange(bob.pub) == bob.exchange(alice.pub)`
- `_fix_secret(n)`: `n & ~7` (clear low 3 bits), `n & ~(128 << 248)` (clear bit 255), `n | (64 << 248)` (set bit 254)

---

## 5. Ed25519 Signatures (`Ed25519.py`)

### 5.1 Public Classes

**`class Ed25519PrivateKey`**
| Method | Description |
|--------|-------------|
| `__init__(self, seed)` | Store seed, create `ed25519.SigningKey(seed)` |
| `generate()` | `from_private_bytes(os.urandom(32))` |
| `from_private_bytes(data)` | Constructor with 32-byte seed |
| `private_bytes()` | Return seed (32 bytes) |
| `public_key()` | Return `Ed25519PublicKey(vk_s)` |
| `sign(message)` | Delegate to `SigningKey.sign(message)` → 64-byte signature |

**`class Ed25519PublicKey`**
| Method | Description |
|--------|-------------|
| `__init__(self, seed)` | Store seed, create `ed25519.VerifyingKey(seed)` |
| `from_public_bytes(data)` | Constructor with 32-byte public key |
| `public_bytes()` | `vk.to_bytes()` → 32 bytes |
| `verify(signature, message)` | Delegate to `VerifyingKey.verify()`. Raises on invalid. |

### 5.2 Edge Cases & Failure Modes

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| S-1 | Sign with empty message | `message = b""` | Should produce valid 64-byte sig |
| S-2 | Verify with wrong signature | Arbitrary bytes | `verify()` raises `BadSignatureError` or `Exception` |
| S-3 | Verify with wrong public key | Different key | Returns False |
| S-4 | Verify with tampered message | Message modified after signing | Returns False |
| S-5 | Verify with wrong-length signature | Not 64 bytes | `checkvalid` raises "signature length is wrong" |
| S-6 | Verify with wrong-length public key | Not 32 bytes | `checkvalid` raises "public-key length is wrong" |
| S-7 | Verify with identity (neutral) element | Zero public key | `bytes_to_element` raises ValueError |

---

## 6. Pure25519 Low-Level (`pure25519/*`)

### 6.1 `eddsa.py` — Core Ed25519 Math

| Function | Description |
|----------|-------------|
| `H(m)` | SHA-512 hash |
| `publickey(seed)` | Derive 32-byte public key from 32-byte seed |
| `Hint(m)` | SHA-512 → int (little-endian) |
| `signature(m, sk, pk)` | Ed25519 signature: `R_bytes + S_bytes` (64 bytes) |
| `checkvalid(s, m, pk)` | Verify Ed25519 signature. Returns bool. |
| `create_signing_key()` | `os.urandom(32)` |
| `create_verifying_key(signing_key)` | `publickey(signing_key)` |
| `sign(skbytes, msg)` | Convenience: returns 64-byte signature only |
| `verify(vkbytes, sig, msg)` | Convenience: returns True or raises ValueError |

### 6.2 `ed25519_oop.py` — OOP Wrappers

| Class/Method | Description |
|--------------|-------------|
| `SigningKey.__init__(sk_s, prefix, encoding)` | Accepts 32-byte seed or 64-byte (seed+pubkey). Supports prefix removal and ASCII decoding. |
| `SigningKey.to_bytes(prefix)` | Return `prefix + self.sk_s` (64 bytes) |
| `SigningKey.to_seed(prefix)` | Return `prefix + seed` (first 32 bytes) |
| `SigningKey.to_ascii(prefix, encoding)` | Base64/base32/hex encoding with prefix |
| `SigningKey.get_verifying_key()` | Return `VerifyingKey` |
| `SigningKey.sign(msg, prefix, encoding)` | Sign and optionally ASCII-encode |
| `VerifyingKey.__init__(vk_s, prefix, encoding)` | 32-byte public key with prefix/encoding support |
| `VerifyingKey.to_bytes(prefix)` | Return `prefix + vk_s` |
| `VerifyingKey.to_ascii(prefix, encoding)` | ASCII encoding |
| `VerifyingKey.verify(sig, msg, prefix, encoding)` | Verify with prefix/encoding support. Raises `BadSignatureError` on failure. |
| `create_keypair(entropy)` | Generate seed → SigningKey + VerifyingKey |
| `to_ascii(s_bytes, prefix, encoding)` | Bytes → ASCII with prefix |
| `from_ascii(s_ascii, prefix, encoding)` | ASCII → bytes with prefix validation |
| `remove_prefix(s_bytes, prefix)` | Strip prefix or raise `BadPrefixError` |

### 6.3 `basic.py` — Group Arithmetic

| Class/Function | Description |
|----------------|-------------|
| `ElementOfUnknownGroup` | Points from any subgroup (order 1,2,4,8, L, 2L, 4L, 8L). Has `add()`, `scalarmult()`, `to_bytes()`, `__eq__`. |
| `Element(ElementOfUnknownGroup)` | Points in main 1*L subgroup only. Overrides `scalarmult(s)` with `s % L`. Has `negate()`, `subtract()`. |
| `_ZeroElement` | Identity element. `add(x)=x`, `scalarmult(s)=self`. |
| `Base` | Generator point in main subgroup |
| `Zero` | Neutral element |
| `bytes_to_element(bytes)` | Decodes, validates subgroup membership, returns `Element`. Raises ValueError if Zero or wrong subgroup. |
| `bytes_to_unknown_group_element(bytes)` | Accepts any element including Zero. |
| `bytes_to_scalar(s)` | 32 bytes → int |
| `bytes_to_clamped_scalar(s)` | Clamp for Ed25519 private key (set top 2 bits to 01, clear bottom 3) |
| `scalar_to_bytes(y)` | int → 32 bytes |
| `encodepoint(P)` | Point → 32 bytes (LE y, MSB = x&1) |
| `decodepoint(s)` | 32 bytes → (x,y) point. Raises `NotOnCurve` if not on curve. |
| `isoncurve(P)` | Check curve equation |
| `xrecover(y)` | Recover x coordinate from y |
| `arbitrary_element(seed)` | Yields a random element in the main subgroup (not uniform DL) |
| `double_element(pt)` | Extended→extended point doubling |
| `add_elements(pt1, pt2)` | Extended→extended addition (unified) |
| `scalarmult_element_safe_slow(pt, n)` | Constant-time scalar mult, works with any subgroup |
| `scalarmult_element(pt, n)` | Faster scalar mult, only for main subgroup |

### 6.4 `_ed25519.py` — Adapter

| Function | Description |
|----------|-------------|
| `publickey(seed32)` | Returns `(vk32, seed32+vk32)` — the 64-byte private key format |
| `sign(msg, skvk)` | Sign with 64-byte private key, returns `sig+msg` |
| `open(sigmsg, vk)` | Verify and return message. Raises `BadSignatureError` on failure. |
| `BadSignatureError` | Exception class |

### 6.5 Edge Cases — Pure25519

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| P-1 | Decode point with invalid y-coordinate | Off-curve point | `NotOnCurve` raised |
| P-2 | Decode all-zero bytes | Identity element | Returns Zero |
| P-3 | Scalar mult by zero | n=0 | Returns (0,1) (affine identity) |
| P-4 | Scalar mult with n < 0 | Negative scalar | `assert n >= 0` |
| P-5 | Add elements of wrong type | Non-Element argument | `TypeError` |
| P-6 | Wrong subgroup element via `bytes_to_element` | Element not in 1*L | `ValueError("element is not in the right group")` |
| P-7 | `remove_prefix` with wrong prefix | Prefix mismatch | `BadPrefixError` |
| P-8 | `SigningKey` with wrong-length key | Not 32 or 64 bytes | `ValueError` |
| P-9 | `verify` with mismatched signature | Valid sig, wrong message | `BadSignatureError` |
| P-10 | Decode point with invalid y that maps to valid x but off-curve | 50% of y values | `NotOnCurve` raised |

---

## 7. AES-128-CBC (`aes/aes128.py`)

### 7.1 Public Class

**`class AES128`**

| Method | Description |
|--------|-------------|
| `__init__(key)` | 16-byte key, expands to 11 round keys |
| `_expand_key(master_key)` | Key schedule, returns 11x 4x4 matrices |
| `_encrypt_block(plaintext)` | Single 16-byte block encrypt (ECB core) |
| `_decrypt_block(ciphertext)` | Single 16-byte block decrypt (ECB core) |
| `encrypt(plaintext, iv)` | CBC mode encrypt. `assert len(plaintext) % 16 == 0` and `assert len(iv) == 16`. |
| `decrypt(ciphertext, iv)` | CBC mode decrypt. `assert len(iv) == 16`. |

### 7.2 Internal Functions (shared with aes256.py)

`add_round_key`, `sub_bytes`, `inv_sub_bytes`, `shift_rows`, `inv_shift_rows`, `mix_columns`, `inv_mix_columns`, `mix_single_column`, `bytes2matrix`, `matrix2bytes`, `xor_bytes`, `split_blocks`

### 7.3 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| A128-1 | Wrong key length | `len(key) != 16` | `AssertionError` |
| A128-2 | Wrong IV length for encrypt | `len(iv) != 16` | `AssertionError` |
| A128-3 | Plaintext not block-aligned (CBC) | `len(pt) % 16 != 0` | `AssertionError` |
| A128-4 | Single block encrypt/decrypt | 16-byte input | Round-trips correctly |
| A128-5 | Multi-block encrypt/decrypt | N*16 bytes | Round-trips correctly |
| A128-6 | Empty plaintext | `b""` | Passes (len 0 % 16 == 0) |

---

## 8. AES-256-CBC (`aes/aes256.py`)

### 8.1 Public Class

**`class AES256`**

| Method | Description |
|--------|-------------|
| `__init__(master_key)` | 32-byte key, 14 rounds |
| `_expand_key(master_key)` | Key schedule (uses S-box on 4th column for 256-bit key) |
| `encrypt_block(plaintext)` | Single 16-byte block (ECB) |
| `decrypt_block(ciphertext)` | Single 16-byte block (ECB) |
| `encrypt_cbc(plaintext, iv)` | CBC mode. Validates IV length (raises ValueError). |
| `decrypt_cbc(ciphertext, iv)` | CBC mode. Validates IV length (raises ValueError). |

### 8.2 Key Differences from AES128

- Key size: 32 bytes (vs 16)
- Rounds: 14 (vs 10)
- Key schedule: additional S-box operation every 4th column
- Methods named `encrypt_cbc`/`decrypt_cbc` (vs `encrypt`/`decrypt` in AES128)
- `encrypt_block`/`decrypt_block` are public (vs private `_encrypt_block`/`_decrypt_block`)

### 8.3 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| A256-1 | Wrong key length | `len(key) != 32` | `AssertionError` |
| A256-2 | Wrong IV length | `len(iv) != 16` | `ValueError` |
| A256-3 | Empty plaintext | `b""` | Returns `b""` (passes split_blocks with require_padding=False default) |

---

## 9. AES Wrappers (`AES.py`)

### 9.1 Public Classes

**`class AES_128_CBC`** — Provider-aware static methods
| Method | Description |
|--------|-------------|
| `encrypt(plaintext, key, iv)` | CBC encrypt via internal or PyCA |
| `decrypt(ciphertext, key, iv)` | CBC decrypt via internal or PyCA |

**`class AES_256_CBC`** — Provider-aware static methods
| Method | Description |
|--------|-------------|
| `encrypt(plaintext, key, iv)` | CBC encrypt via internal or PyCA |
| `decrypt(ciphertext, key, iv)` | CBC decrypt via internal or PyCA |

### 9.2 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| AESW-1 | AES_128_CBC encrypt with wrong key length | `len(key) != 16` | `ValueError` |
| AESW-2 | AES_256_CBC encrypt with wrong key length | `len(key) != 32` | `ValueError` |
| AESW-3 | Provider difference | same inputs, diff providers | Must produce identical output (cross-provider compatibility) |

---

## 10. Token AEAD (`Token.py`)

### 10.1 Public Class

**`class Token`** — Encrypt-then-MAC AEAD (Fernet-derived, without version/timestamp)

**Constants:**
- `TOKEN_OVERHEAD = 48` bytes (16 IV + ciphertext + 32 HMAC)

| Method | Description |
|--------|-------------|
| `generate_key(mode=AES_256_CBC)` | Static: 32 bytes for AES-128 or 64 bytes for AES-256 |
| `__init__(key, mode=AES)` | Splits key into signing key (first half) and encryption key (second half). Validates key length is 32 or 64 bytes. |
| `verify_hmac(token)` | Check last 32 bytes = HMAC-SHA256(signing_key, token[:-32]). Returns bool. |
| `encrypt(data)` | PKCS7-pad, AES-CBC encrypt with random IV, HMAC-SHA256 tag. Returns `IV + ciphertext + HMAC`. |
| `decrypt(token)` | Verify HMAC, decrypt, PKCS7-unpad. Raises ValueError if HMAC invalid or decrypt fails. |

### 10.2 Token Format

```
[16 bytes IV][N bytes ciphertext][32 bytes HMAC-SHA256]
Total minimum: 16 + 1 + 32 = 49 bytes (PKCS7 pads to at least 16 bytes output)
Overhead constant: 48 bytes (IV 16 + HMAC 32)
```

### 10.3 Key Splitting

- 32-byte key → AES-128 mode: `signing_key = key[:16]`, `encryption_key = key[16:]`
- 64-byte key → AES-256 mode: `signing_key = key[:32]`, `encryption_key = key[32:]`

### 10.4 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| T-1 | Key is None | `__init__(key=None)` | `ValueError` |
| T-2 | Key wrong length (not 32 or 64) | e.g., 16 bytes | `ValueError` |
| T-3 | Invalid mode | `mode=AES_128_CBC` directly | `TypeError` (only `AES` accepted) |
| T-4 | Encrypt with non-bytes data | `data = "string"` | `TypeError` |
| T-5 | Decrypt with non-bytes token | `token = "string"` | `TypeError` |
| T-6 | Decrypt with tampered HMAC | Token modified after encrypt | `ValueError("Token HMAC was invalid")` |
| T-7 | Decrypt with truncated token | `< 48 bytes total` | `verify_hmac` → `ValueError("Cannot verify HMAC on token of only N bytes")` since `len <= 32` |
| T-8 | Decrypt with corrupted ciphertext | Ciphertext bytes flipped | `ValueError("Could not decrypt token: ...")` |
| T-9 | Round-trip: encrypt then decrypt empty data | `data = b""` | Should succeed (PKCS7 pads) |

---

## 11. HKDF Derivation (`HKDF.py`)

### 11.1 Public Function

`hkdf(length=None, derive_from=None, salt=None, context=None)` — RFC 5869 HKDF using HMAC-SHA256

Algorithm:
1. If salt is None or empty: salt = 32 zero bytes
2. If context is None: context = b""
3. PRK = HMAC-SHA256(salt, IKM)
4. For i in 1..ceil(L/hash_len): T(i) = HMAC-SHA256(PRK, T(i-1) + context + i)
5. Return first `length` bytes

### 11.2 Defaults

- hash_len = 32 (SHA-256)
- salt default: `bytes([0] * 32)`
- context default: `b""`

### 11.3 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| H-1 | length is None | `hkdf()` | `ValueError("Invalid output key length")` |
| H-2 | length < 1 | `hkdf(length=0)` | `ValueError("Invalid output key length")` |
| H-3 | derive_from is None | `hkdf(length=32, derive_from=None)` | `ValueError("Cannot derive key from empty input material")` |
| H-4 | derive_from is empty bytes | `hkdf(length=32, derive_from=b"")` | `ValueError("Cannot derive key from empty input material")` |
| H-5 | Empty salt (None) | `hkdf(... salt=None)` | Uses 32 zero bytes |
| H-6 | Empty salt (b"") | `hkdf(... salt=b"")` | Uses 32 zero bytes |
| H-7 | Context is None | `hkdf(... context=None)` | Uses `b""` |
| H-8 | Long output (> 32 bytes) | `length=64` | Multiple HMAC iterations |
| H-9 | Output length exactly 32 | `length=32` | Single HMAC iteration (i=1) |
| H-10 | Output length < 32 | `length=16` | Truncated from first block |

---

## 12. HMAC (`HMAC.py`)

### 12.1 Public Class & Functions

**`class HMAC`** — RFC 2104

| Method | Description |
|--------|-------------|
| `__init__(key, msg, digestmod)` | Key must be bytes/bytearray. digestmod defaults to `hashlib.sha256`. |
| `update(msg)` | Feed data |
| `digest()` | Return HMAC value |
| `hexdigest()` | Hex HMAC value |
| `copy()` | Clone HMAC state |

**`new(key, msg, digestmod)`** — Factory function, returns `HMAC` instance

**`digest(key, msg, digest)`** — Single-shot HMAC

### 12.2 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| HM-1 | Key is wrong type | `key = 123` | `TypeError` |
| HM-2 | No digestmod | `HMAC(key=b"k", digestmod=None)` | `TypeError("Missing required parameter 'digestmod'")` |
| HM-3 | Key longer than block size (64 bytes) | `len(key) > 64` | Key is hashed first |
| HM-4 | Empty message | `msg = b""` | Produces valid HMAC |
| HM-5 | Empty key | `key = b""` | Produces valid HMAC (zero-padded) |

---

## 13. PKCS7 Padding (`PKCS7.py`)

### 13.1 Public Class

**`class PKCS7`**

| Method | Description |
|--------|-------------|
| `pad(data, bs=16)` | Pad data to multiple of bs. Always adds at least 1 byte. |
| `unpad(data, bs=16)` | Remove padding. Raises `ValueError` if padding byte > bs. |

### 13.2 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| PK-1 | Data already block-aligned | `data` length is multiple of 16 | Adds full block of padding (16 bytes of 0x10) |
| PK-2 | Empty data | `data = b""` | Adds 16 bytes of padding |
| PK-3 | Invalid padding byte | Last byte > block size | `ValueError("Cannot unpad, invalid padding length of N bytes")` |
| PK-4 | Corrupted padding | Padding bytes inconsistent | Returns wrong data (doesn't validate padding bytes beyond last) |
| PK-5 | Zero byte as last byte | `data[-1] = 0` | `ValueError` (0 > 16 is false, but 0 is < 1 which would leave extra data) |

**Important:** `unpad` only checks that `data[-1] <= bs`, it does NOT verify that all padding bytes have the expected value. This is a potential oracle.

---

## 14. Hashes (`Hashes.py`, `SHA256.py`, `SHA512.py`)

### 14.1 `Hashes.py`

| Function | Description |
|----------|-------------|
| `sha256(data)` | SHA-256 hash, returns 32 bytes. Uses `hashlib.sha256` if available, else pure Python. |
| `sha512(data)` | SHA-512 hash, returns 64 bytes. Uses `hashlib.sha512` if available, else pure Python. |
| `file_sha256(file)` | Hash file object. Requires `hashlib`. |

### 14.2 `SHA256.py` — Pure Python

**`class sha256`** — Standard SHA-256 (FIPS 180-4)
| Method | Description |
|--------|-------------|
| `__init__(m)` | Initialize state, optionally ingest `m` |
| `update(m)` | Feed bytes |
| `digest()` | Finalize, return 32 bytes |
| `hexdigest()` | Hex digest |
| `copy()` | Deep copy |

Blocksize=64, digest_size=32, 64 rounds.

### 14.3 `SHA512.py` — Pure Python

**`class sha512`** — Standard SHA-512 (FIPS 180-4)
| Method | Description |
|--------|-------------|
| `__init__(m)` | Initialize state |
| `update(m)` | Feed bytes |
| `digest()` | Finalize, return 64 bytes |
| `hexdigest()` | Hex digest |
| `copy()` | Deep copy |

Blocksize=128, digest_size=64, 80 rounds.

### 14.4 Edge Cases — Hashes

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| SH-1 | Empty data | `sha256(b"")`, `sha512(b"")` | Returns standard empty hash |
| SH-2 | Non-bytes input to pure python | `sha256(123)` | `TypeError` |
| SH-3 | `file_sha256` without hashlib | No `hashlib` module | `SystemError` |
| SH-4 | Copy then update | Original and copy diverge correctly | `copy()` is independent |

---

## 15. Provider Selection (`Provider.py`)

### 15.1 Constants & State Machine

```
PROVIDER_NONE     = 0x00
PROVIDER_INTERNAL = 0x01
PROVIDER_PYCA     = 0x02
```

**State machine:**
1. Check if `FORCE_INTERNAL` is True (default False)
2. Try importing `cryptography`
3. If version >= 2.8 or >= 3.x: use PyCA
4. Otherwise: use internal
5. Set `PROVIDER` constant

### 15.2 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| PR-1 | PyCA import fails | cryptography not installed | Falls back to internal |
| PR-2 | PyCA version too old | cryptography 2.7 | Falls back to internal |
| PR-3 | `backend()` returns string | N/A | "internal" or "openssl, PyCA X.Y.Z" |

---

## 16. PyCA Proxies (`Proxies.py`)

### 16.1 Public Classes

**`class X25519PrivateKeyProxy`** — Wraps PyCA `X25519PrivateKey`. Uniform API: `generate()`, `from_private_bytes()`, `private_bytes()`, `public_key()`, `exchange()`.

**`class X25519PublicKeyProxy`** — Wraps PyCA `X25519PublicKey`. `from_public_bytes()`, `public_bytes()`.

**`class Ed25519PrivateKeyProxy`** — Wraps PyCA `Ed25519PrivateKey`. `generate()`, `from_private_bytes()`, `private_bytes()`, `public_key()`, `sign()`.

**`class Ed25519PublicKeyProxy`** — Wraps PyCA `Ed25519PublicKey`. `from_public_bytes()`, `public_bytes()`, `verify()`.

### 16.2 Edge Cases

| # | Failure Mode | Trigger | Expected Behavior |
|---|-------------|---------|-------------------|
| PX-1 | Cross-provider compatibility | Internal vs PyCA keys | Same inputs must produce same outputs |
| PX-2 | Proxy exchange with raw bytes | Not supported (expects proxy) | Would fail — proxy's `exchange` expects proxy object |

---

## 17. Proposed RTCP Opcodes

### 17.1 New Opcodes Needed

| Opcode | Direction | Description |
|--------|-----------|-------------|
| `crypto_hash` | C→S | Compute SHA-256/SHA-512 hash of given data |
| `crypto_hmac` | C→S | Compute HMAC-SHA256 of key + data |
| `crypto_hkdf` | C→S | Derive key via HKDF |
| `crypto_pkcs7` | C→S | PKCS7 pad/unpad data |
| `crypto_aes_encrypt` | C→S | AES-CBC encrypt with given key/IV |
| `crypto_aes_decrypt` | C→S | AES-CBC decrypt with given key/IV |
| `crypto_token_generate_key` | C→S | Generate a Token-compatible key |
| `crypto_token_encrypt` | C→S | Token.encrypt with given key |
| `crypto_token_decrypt` | C→S | Token.decrypt with given key |
| `crypto_x25519_gen` | C→S | Generate X25519 keypair, return pubkey |
| `crypto_x25519_exchange` | C→S | ECDH exchange between two keys |
| `crypto_ed25519_gen` | C→S | Generate Ed25519 keypair, return pubkey |
| `crypto_ed25519_sign` | C→S | Sign message with private key |
| `crypto_ed25519_verify` | C→S | Verify signature with public key |
| `identity_create` | C→S | Create new Identity, return pubkey + hash |
| `identity_load` | C→S | Load Identity from privkey bytes |
| `identity_encrypt` | C→S | Encrypt for a known public key |
| `identity_decrypt` | C→S | Decrypt with known private key |
| `identity_sign` | C→S | Sign with private key |
| `identity_validate` | C→S | Validate with public key |
| `identity_prove` | C→S | Generate proof packet |
| `identity_ratchet_gen` | C→S | Generate ratchet keypair |
| `identity_ratchet_encrypt` | C→S | Encrypt using specific ratchet |
| `identity_ratchet_decrypt` | C→S | Decrypt trying ratchets |
| `identity_announce_validate` | C→S | Validate announce packet data |
| `provider_info` | C→S | Return current crypto provider |

### 17.2 Modifications to Existing Opcodes

The existing `identity` opcode could be extended with sub-commands:
- `identity` with `action: "create"` → create new identity
- `identity` with `action: "load_from_bytes"` and `prv_bytes` → load identity
- `identity` with `action: "get_hash"` → return identity hash
- `identity` with `action: "get_public_key"` → return pubkey

---

## 18. Complete Test Case Matrix

### Category 1: Identity — Key Generation

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| I-KG-1 | Create identity with `create_keys=True` | All 8 key slots populated, hash derived | `identity_create` |
| I-KG-2 | Create identity with `create_keys=False` | All key slots None | `identity_create(create_keys=False)` |
| I-KG-3 | Generated private key length | 64 bytes | `identity_create` + check output |
| I-KG-4 | Generated public key length | 64 bytes | `identity_create` + check output |
| I-KG-5 | Identity hash is truncated SHA-256 of pubkey | 20 bytes (default TRUNCATED_HASHLENGTH/8) | `identity_create` + check |
| I-KG-6 | Two consecutive identity creations produce different keys | Different hashes | `identity_create` ×2 |
| I-KG-7 | `from_bytes()` with valid private key | Identity with correct pubkey | `identity_load` |
| I-KG-8 | `from_bytes()` with invalid data (wrong length) | Returns None | `identity_load` with bad data |
| I-KG-9 | Round-trip: create → to_file → from_file | Same identity hash | `identity_create` + manual verify |

### Category 2: Identity — Signature Verification

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| I-SIG-1 | Sign a message and verify with same identity | Valid | `identity_sign`, `identity_validate` |
| I-SIG-2 | Sign with different identity than verifier | Invalid | `identity_sign` (A) + `identity_validate` (B) |
| I-SIG-3 | Sign empty message | Valid 64-byte signature | `identity_sign(b"")` |
| I-SIG-4 | Sign large message (1MB) | Valid | `identity_sign` + `identity_validate` |
| I-SIG-5 | Tampered message after signing | Invalid | Modify message, `identity_validate` |
| I-SIG-6 | Tampered signature | Invalid | Modify sig byte, `identity_validate` |
| I-SIG-7 | Sign with only public key (no privkey) | `KeyError` | Load pubkey-only, try sign |
| I-SIG-8 | Validate with only private key | `KeyError` | Load privkey-only, try validate |
| I-SIG-9 | Signature is deterministic | Same message → same sig | Sign twice, compare |

### Category 3: Identity — Encryption/Decryption

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| I-ENC-1 | Encrypt + decrypt round-trip | Original plaintext | `identity_encrypt`, `identity_decrypt` |
| I-ENC-2 | Encrypt with empty plaintext | Round-trips correctly | Encrypt `b""` then decrypt |
| I-ENC-3 | Encrypt with no public key | `KeyError` | `identity_encrypt` on empty identity |
| I-ENC-4 | Decrypt with no private key | `KeyError` | `identity_decrypt` on empty identity |
| I-ENC-5 | Decrypt with wrong identity | Returns `None` | Encrypt with A, decrypt with B |
| I-ENC-6 | Decrypt tampered ciphertext | Returns `None` | Flip byte in token, decrypt |
| I-ENC-7 | Decrypt with truncated token | Returns `None` | Chop token bytes, decrypt |
| I-ENC-8 | Token overhead check: ciphertext = 48 + len(plaintext) + padding | Exact size match | Encrypt known plaintext |
| I-ENC-9 | Ephemeral key prepended | Token starts with 32 bytes of pubkey | Encrypt, check first 32 bytes |
| I-ENC-10 | Encrypt + decrypt with legacy key length | Uses `DERIVED_KEY_LENGTH_LEGACY` | Compare outputs |

### Category 4: Identity — Ratchet Encryption

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| I-RAT-1 | Generate ratchet key | 32 bytes | `identity_ratchet_gen` |
| I-RAT-2 | Encrypt with ratchet, decrypt with same ratchet | Round-trips | `identity_ratchet_encrypt`, `identity_ratchet_decrypt` |
| I-RAT-3 | Encrypt with ratchet, decrypt without (fallback to identity) | Round-trips | Ratchet encrypt, identity decrypt |
| I-RAT-4 | Encrypt without ratchet, decrypt with ratchet enforcement=enforce | Returns None | Regular encrypt, decryption with enforce_ratchets=true and no matching ratchet |
| I-RAT-5 | Encrypt with ratchet, decrypt with wrong ratchet + enforcement | Returns None | Wrong ratchet, enforce_ratchets=true |
| I-RAT-6 | Ratchet ID derivation | `full_hash(ratchet_pub_bytes)[:10]` | Check `current_ratchet_id` |
| I-RAT-7 | Ratchet expiry check | Expired → None | Advance time, check `get_ratchet` |

### Category 5: Identity — Announce Validation

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| I-ANN-1 | Valid announce (no ratchet) | Returns True, stored in known_destinations | Craft announce packet, `identity_announce_validate` |
| I-ANN-2 | Valid announce with ratchet | Returns True, ratchet stored | Craft announce with ratchet flag |
| I-ANN-3 | Invalid signature in announce | Returns False | Tamper signature field |
| I-ANN-4 | Destination hash mismatch | Returns False | Change destination hash |
| I-ANN-5 | Blackholed identity announce | Returns False | Blackhole identity, send announce |
| I-ANN-6 | Public key collision | Returns False | Different key for same dest hash |
| I-ANN-7 | Announce with app_data | App data remembered | Include app_data, verify via `recall_app_data` |
| I-ANN-8 | `only_validate_signature=True` | Returns True, not stored | Validate only flag |

### Category 6: Crypto — ECDH Key Exchange

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-ECDH-1 | Generate X25519 private key | 32 bytes | `crypto_x25519_gen` |
| C-ECDH-2 | Derive public key from private key | 32 bytes | `crypto_x25519_gen` + check pubkey |
| C-ECDH-3 | ECDH exchange: Alice × Bob | Same shared secret | `crypto_x25519_exchange` |
| C-ECDH-4 | ECDH is commutative | A×B == B×A | Exchange both directions |
| C-ECDH-5 | ECDH with raw bytes for peer key | Same result as with pubkey object | `exchange(bytes)` |
| C-ECDH-6 | Invalid public key bytes (wrong length) | ValueError | `from_public_bytes(b"abc")` |
| C-ECDH-7 | Private key clamping verification | Key bits 0-2 cleared, bit 254 set | Inspect raw bytes after creation |
| C-ECDH-8 | Two generated keys are different | Different pubkeys | Generate twice |
| C-ECDH-9 | Private → Public → Private round-trip | Same private key bytes | `private_bytes()` after re-load |

### Category 7: Crypto — Ed25519 Signatures

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-ED-1 | Generate Ed25519 private key | 32 bytes | `crypto_ed25519_gen` |
| C-ED-2 | Derive public key from private | 32 bytes | Generate + get pubkey |
| C-ED-3 | Sign and verify with same keypair | Valid | `crypto_ed25519_sign`, `crypto_ed25519_verify` |
| C-ED-4 | Verify with wrong public key | Invalid | Sign with A, verify with B |
| C-ED-5 | Sign empty message | Valid 64-byte signature | `sign(b"")` |
| C-ED-6 | Verify with wrong-length signature | ValueError | `verify` with 32-byte "sig" |
| C-ED-7 | Verify with wrong-length pubkey | ValueError | `verify` with 16-byte pubkey |
| C-ED-8 | Pure25519 self-test vector | Matches known test | Run `selftest()` from ed25519_oop.py |

### Category 8: Crypto — AES-CBC Encrypt/Decrypt

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-AES-1 | AES-128-CBC round-trip | Original plaintext | `crypto_aes_encrypt(key=16B)`, `crypto_aes_decrypt` |
| C-AES-2 | AES-256-CBC round-trip | Original plaintext | `crypto_aes_encrypt(key=32B)`, `crypto_aes_decrypt` |
| C-AES-3 | AES-128: wrong key length (not 16) | ValueError | Encrypt with 15-byte key |
| C-AES-4 | AES-256: wrong key length (not 32) | ValueError | Encrypt with 31-byte key |
| C-AES-5 | AES-256: wrong IV length | ValueError | Decrypt with 15-byte IV |
| C-AES-6 | Multi-block encryption (N*16 bytes) | Correct round-trip | Encrypt 32 bytes, decrypt |
| C-AES-7 | Empty plaintext (0 bytes) | Empty ciphertext | AES-256 encrypt empty |
| C-AES-8 | CBC mode: same plaintext, different IV → different ciphertext | Different ciphertexts | Encrypt same data with 2 IVs |
| C-AES-9 | Deterministic with same IV and key | Same ciphertext | Encrypt twice same params |
| C-AES-10 | Cross-provider compatibility | Internal == PyCA output | Run both providers, compare (requires both installed) |

### Category 9: Crypto — HKDF Derivation

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-HKDF-1 | HKDF with default salt/context | 32-byte output | `crypto_hkdf(length=32, derive_from=...)` |
| C-HKDF-2 | HKDF with explicit salt | Correct derivation | `crypto_hkdf` with salt |
| C-HKDF-3 | HKDF with explicit context | Correct derivation | `crypto_hkdf` with context |
| C-HKDF-4 | HKDF length = 0 | ValueError | `crypto_hkdf(length=0)` |
| C-HKDF-5 | HKDF length = None | ValueError | Omit length |
| C-HKDF-6 | HKDF derive_from = None | ValueError | Omit derive_from |
| C-HKDF-7 | HKDF derive_from = empty bytes | ValueError | `derive_from=b""` |
| C-HKDF-8 | HKDF salt = None/empty | Uses zero-filled 32-byte salt | `salt=None` and `salt=b""` produce same output |
| C-HKDF-9 | HKDF context = None | Same as context=b"" | Compare outputs |
| C-HKDF-10 | HKDF long output (64 bytes) | Multiple iterations | `length=64` |
| C-HKDF-11 | HKDF output matches RFC 5869 test vectors | Exact match | Use test vectors from RFC 5869 Appendix A |

### Category 10: Crypto — Token AEAD

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-TK-1 | Generate 128-bit token key | 32 bytes | `crypto_token_generate_key(mode=AES_128_CBC)` |
| C-TK-2 | Generate 256-bit token key | 64 bytes | `crypto_token_generate_key(mode=AES_256_CBC)` |
| C-TK-3 | Token encrypt + decrypt round-trip | Original data | `crypto_token_encrypt`, `crypto_token_decrypt` |
| C-TK-4 | Token encrypt with empty data | Decrypts to empty | Encrypt `b""`, decrypt |
| C-TK-5 | Token decrypt with wrong key | ValueError | Encrypt with K1, decrypt with K2 |
| C-TK-6 | Token decrypt with tampered HMAC | ValueError | Modify last 32 bytes, decrypt |
| C-TK-7 | Token decrypt with truncated token | ValueError | Send only 20 bytes |
| C-TK-8 | Token decrypt with corrupted IV | ValueError (CBC padding error or garbage) | Modify first IV byte, decrypt |
| C-TK-9 | Token key splitting: 32-byte key → AES-128 mode | Signing 16 + Encrypt 16 | Verify internal (provider-side) |
| C-TK-10 | Token key splitting: 64-byte key → AES-256 mode | Signing 32 + Encrypt 32 | Verify internal |
| C-TK-11 | Token with non-bytes data | TypeError | `encrypt(data=123)` |
| C-TK-12 | Token with key=None | ValueError | `__init__(key=None)` |

### Category 11: Crypto — HMAC

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-HM-1 | HMAC with key + message | Correct digest | `crypto_hmac(key, msg)` |
| C-HM-2 | HMAC empty key | Valid digest | `key=b""` |
| C-HM-3 | HMAC empty message | Valid digest | `msg=b""` |
| C-HM-4 | HMAC key longer than block size (64B) | Key is hashed first | `key=os.urandom(80)` |
| C-HM-5 | HMAC matches RFC 4231 test vectors | Exact match | Known test vector |
| C-HM-6 | HMAC.key is wrong type (int) | TypeError | `key=123` |
| C-HM-7 | HMAC with no digestmod | TypeError | `digestmod=None` |

### Category 12: Crypto — PKCS7 Padding

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-PK-1 | Pad 0 bytes to 16-byte block | 16 bytes of 0x10 | `crypto_pkcs7 pad data=b""` |
| C-PK-2 | Pad 16 bytes (already aligned) | 32 bytes (last 16 = 0x10) | `crypto_pkcs7 pad data=16B` |
| C-PK-3 | Pad 15 bytes | 16 bytes (last byte = 0x01) | `crypto_pkcs7 pad data=15B` |
| C-PK-4 | Pad 1 byte | 16 bytes (last 15 = 0x0F) | `crypto_pkcs7 pad data=b"x"` |
| C-PK-5 | Unpad valid padding | Original data | Pad → Unpad round-trip |
| C-PK-6 | Unpad with invalid last byte (> 16) | ValueError | `unpad` data ending in `\x20` |
| C-PK-7 | Unpad with last byte = 0 | ValueError (0 < 1, but unpad would remove 0 bytes and leave extra) | Actually 0 <= 16 so it passes, but returns data with extra trailing byte |
| C-PK-8 | Custom block size | Works correctly | `pad(data, bs=32)`, `unpad(data, bs=32)` |

### Category 13: Crypto — SHA-256/SHA-512

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-SH-1 | SHA-256 of empty string | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | `crypto_hash(algorithm="sha256", data=b"")` |
| C-SH-2 | SHA-256 of known string | Matches reference | `crypto_hash(algorithm="sha256", data=b"abc")` |
| C-SH-3 | SHA-512 of empty string | Known value | `crypto_hash(algorithm="sha512", data=b"")` |
| C-SH-4 | SHA-512 of known string | Matches reference | Test with reference vectors |
| C-SH-5 | SHA-256 large data (>64-byte block) | Multiple rounds | `data=b"x"*1000` |
| C-SH-6 | SHA-256 incremental: update split | Same as single update | Split update across 2 calls |
| C-SH-7 | SHA-256 copy: update copy, original unchanged | Different digests | Copy then update only one |
| C-SH-8 | `Identity.full_hash()` = `sha256()` | Same result | Compare outputs |
| C-SH-9 | `Identity.truncated_hash()` = first N bytes of full_hash | Correct truncation | Compare lengths |

### Category 14: Provider Detection

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-PR-1 | Provider returns correct string | "internal" or "openssl, PyCA X.Y.Z" | `provider_info` |
| C-PR-2 | Same operations work on both providers | Identical outputs | Run key test suite on both |

### Category 15: Pure25519 Edge Cases

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| C-PU-1 | Decode point from known bytes | Valid element | `bytes_to_element(known_pk)` |
| C-PU-2 | Decode all-zero bytes → Zero | Zero element | `bytes_to_unknown_group_element(zero_bytes)` |
| C-PU-3 | Decode off-curve point | NotOnCurve exception | Bad bytes → `decodepoint()` |
| C-PU-4 | Scalar mult by 0 → Zero | Identity | Scalarmult with n=0 |
| C-PU-5 | Scalar mult by 1 → same point | Original point | Scalarmult with n=1 |
| C-PU-6 | `arbitrary_element()` returns main subgroup element | Scalar mult by L is Zero | Verify subgroup membership |
| C-PU-7 | Element equality | Same bytes → equal | Compare identical and different elements |

### Category 16: Static Storage Lifecycle

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| S-LC-1 | `remember()` stores destination | Entry in known_destinations | Call remember, check internal state |
| S-LC-2 | `recall()` retrieves stored identity | Identity with correct pubkey | remember → recall |
| S-LC-3 | `recall_app_data()` returns stored data | Correct bytes | remember with app_data → recall_app_data |
| S-LC-4 | `recall()` with unknown hash | None | Non-existent hash |
| S-LC-5 | `recall(from_identity_hash=True)` | Identity from identity hash | Remember → recall by identity hash |
| S-LC-6 | `_used_destination_data()` updates timestamp | Flag set to time | Call _used, check flag |
| S-LC-7 | `_retain_destination_data()` sets flag to -1 | -1 | Retain → inspect |
| S-LC-8 | Storage save/load round-trip | Same data | save_known_destinations → load_known_destinations |

### Category 17: Timing Attack Defense

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| T-DEF-1 | Exchange minimum execution time | >= 2ms | Measure wall time (approximate) |
| T-DEF-2 | T_MAX tracking | Increases with exchange time | Run several exchanges |
| T-DEF-3 | Window reset after DELAY_WINDOW | T_MAX reset | Wait 10s between exchanges |

### Category 18: Integration / Interop

| # | Test | Expected | RTCP Opcodes |
|---|------|----------|--------------|
| I-INT-1 | Full flow: create identity A + B → A encrypts for B → B decrypts | Plaintext recovered | `identity_create` ×2, `identity_encrypt`, `identity_decrypt` |
| I-INT-2 | Sign + announce flow: A signs announce → B validates | Valid | `identity_create` A, craft announce, `identity_announce_validate` on B |
| I-INT-3 | HKDF + Token interop: HKDF output used as Token key | Works end-to-end | HKDF → Token.encrypt → Token.decrypt |
| I-INT-4 | Key encoding round-trip: internal ↔ PyCA | Identical | Generate internal, serialize, load via PyCA (or vice versa) |

---

## Summary

This specification covers **21 source files** across the Reticulum Identity and Cryptography modules.

### Counts

| Category | Test Cases |
|----------|-----------|
| Identity: Key Generation | 9 |
| Identity: Signature Verification | 9 |
| Identity: Encryption/Decryption | 10 |
| Identity: Ratchet Encryption | 7 |
| Identity: Announce Validation | 8 |
| Crypto: ECDH Key Exchange | 9 |
| Crypto: Ed25519 Signatures | 8 |
| Crypto: AES-CBC Encrypt/Decrypt | 10 |
| Crypto: HKDF Derivation | 11 |
| Crypto: Token AEAD | 12 |
| Crypto: HMAC | 7 |
| Crypto: PKCS7 Padding | 8 |
| Crypto: SHA-256/SHA-512 | 9 |
| Provider Detection | 2 |
| Pure25519 Edge Cases | 7 |
| Static Storage Lifecycle | 8 |
| Timing Attack Defense | 3 |
| Integration / Interop | 4 |
| **Total** | **141 test cases** |

### Required New RTCP Opcodes

24 new opcodes are proposed: `crypto_hash`, `crypto_hmac`, `crypto_hkdf`, `crypto_pkcs7`, `crypto_aes_encrypt`, `crypto_aes_decrypt`, `crypto_token_generate_key`, `crypto_token_encrypt`, `crypto_token_decrypt`, `crypto_x25519_gen`, `crypto_x25519_exchange`, `crypto_ed25519_gen`, `crypto_ed25519_sign`, `crypto_ed25519_verify`, `identity_create`, `identity_load`, `identity_encrypt`, `identity_decrypt`, `identity_sign`, `identity_validate`, `identity_prove`, `identity_ratchet_gen`, `identity_ratchet_encrypt`, `identity_ratchet_decrypt`, `identity_announce_validate`, `provider_info`.

Plus sub-command extensions to the existing `identity` opcode.
