"""
WeChat 4.x SQLCipher 4 database decryptor.

Decrypts databases using per-DB encryption keys extracted from process memory.
Parameters: AES-256-CBC, HMAC-SHA512, reserve=80, page_size=4096
"""
import hashlib
import hmac as hmac_mod
import json
import os
import sqlite3
import struct
import sys

from Crypto.Cipher import AES

PAGE_SZ = 4096
KEY_SZ = 32
SALT_SZ = 16
IV_SZ = 16
HMAC_SZ = 64
RESERVE_SZ = 80  # IV(16) + HMAC(64)
SQLITE_HDR = b"SQLite format 3\x00"


def derive_mac_key(enc_key, salt):
    mac_salt = bytes(b ^ 0x3A for b in salt)
    return hashlib.pbkdf2_hmac("sha512", enc_key, mac_salt, 2, dklen=KEY_SZ)


def decrypt_page(enc_key, page_data, pgno):
    iv = page_data[PAGE_SZ - RESERVE_SZ : PAGE_SZ - RESERVE_SZ + IV_SZ]
    if pgno == 1:
        encrypted = page_data[SALT_SZ : PAGE_SZ - RESERVE_SZ]
        decrypted = AES.new(enc_key, AES.MODE_CBC, iv).decrypt(encrypted)
        return bytes(bytearray(SQLITE_HDR + decrypted + b"\x00" * RESERVE_SZ))
    else:
        encrypted = page_data[: PAGE_SZ - RESERVE_SZ]
        decrypted = AES.new(enc_key, AES.MODE_CBC, iv).decrypt(encrypted)
        return decrypted + b"\x00" * RESERVE_SZ


def decrypt_database(db_path, out_path, enc_key_hex):
    """Decrypt a single database file. Returns True on success."""
    enc_key = bytes.fromhex(enc_key_hex)
    file_size = os.path.getsize(db_path)
    total_pages = file_size // PAGE_SZ + (1 if file_size % PAGE_SZ else 0)

    with open(db_path, "rb") as f:
        page1 = f.read(PAGE_SZ)

    if len(page1) < PAGE_SZ:
        return False

    # Verify page 1 HMAC
    salt = page1[:SALT_SZ]
    mac_key = derive_mac_key(enc_key, salt)
    hmac_data = page1[SALT_SZ : PAGE_SZ - RESERVE_SZ + IV_SZ]
    stored_hmac = page1[PAGE_SZ - HMAC_SZ : PAGE_SZ]
    hm = hmac_mod.new(mac_key, hmac_data, hashlib.sha512)
    hm.update(struct.pack("<I", 1))
    if hm.digest() != stored_hmac:
        return False

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(db_path, "rb") as fin, open(out_path, "wb") as fout:
        for pgno in range(1, total_pages + 1):
            page = fin.read(PAGE_SZ)
            if len(page) < PAGE_SZ:
                page = page + b"\x00" * (PAGE_SZ - len(page)) if page else b""
            if not page:
                break
            fout.write(decrypt_page(enc_key, page, pgno))
    return True


def decrypt_all(db_dir, keys_file, out_dir):
    """Decrypt all databases in db_dir using keys from keys_file."""
    with open(keys_file, encoding="utf-8") as f:
        keys = {k: v for k, v in json.load(f).items() if not k.startswith("_")}

    print(f"Loaded {len(keys)} database keys")
    os.makedirs(out_dir, exist_ok=True)

    db_files = []
    for root, _, files in os.walk(db_dir):
        for fname in files:
            if fname.endswith(".db") and not fname.endswith(("-wal", "-shm")):
                path = os.path.join(root, fname)
                rel = os.path.relpath(path, db_dir)
                db_files.append((rel, path, os.path.getsize(path)))
    db_files.sort(key=lambda x: x[2])

    print(f"Found {len(db_files)} database files\n")
    success, failed = 0, 0

    for rel, path, sz in db_files:
        # Look up key with path separator variants
        norm = rel.replace("\\", "/")
        key_info = None
        for variant in (rel, norm, norm.replace("/", "\\")):
            if variant in keys:
                key_info = keys[variant]
                break

        if not key_info:
            print(f"  SKIP {rel} (no key)")
            failed += 1
            continue

        out_path = os.path.join(out_dir, rel)
        print(f"  Decrypting {rel} ({sz / 1024 / 1024:.1f}MB)...", end=" ", flush=True)

        if decrypt_database(path, out_path, key_info["enc_key"]):
            try:
                conn = sqlite3.connect(out_path)
                tables = [t[0] for t in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()]
                conn.close()
                print(f"OK ({len(tables)} tables)")
                success += 1
            except Exception as e:
                print(f"WARN: sqlite check failed: {e}")
                failed += 1
        else:
            print("FAILED (HMAC mismatch)")
            failed += 1

    print(f"\nDone: {success} ok, {failed} failed out of {len(db_files)}")
    return success > 0
