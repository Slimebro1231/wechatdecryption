#!/usr/bin/env python3
"""
WeChat macOS Chat History Decryptor

Extracts encryption keys from a running WeChat process, decrypts the
SQLCipher 4 databases, and exports chat history.

Usage:
    python main.py                      # full pipeline: extract keys, decrypt, list chats
    python main.py --export <id>        # export a specific chat (alias, wxid, or nickname)
    python main.py --keys-only          # just extract keys
    python main.py --decrypt-only       # just decrypt (keys must already exist)
    python main.py --list-chats         # list all available contacts

Prerequisites:
    - macOS with WeChat 4.x running and logged in
    - WeChat must be ad-hoc signed:  sudo codesign --force --deep --sign - /Applications/WeChat.app
    - sudo access (for memory scanning)
    - pip install pycryptodome zstandard
"""
import argparse
import glob
import json
import os
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SCANNER_SRC = os.path.join(SCRIPT_DIR, "find_all_keys_macos.c")
SCANNER_BIN = os.path.join(SCRIPT_DIR, "find_all_keys_macos")


def find_db_dir():
    """Auto-detect the WeChat db_storage directory."""
    container = os.path.expanduser(
        "~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files"
    )
    if not os.path.isdir(container):
        return None

    candidates = glob.glob(os.path.join(container, "*/db_storage"))
    if not candidates:
        return None

    # Pick the most recently modified one
    candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return candidates[0]


def ensure_scanner():
    """Compile the C memory scanner if needed."""
    if os.path.exists(SCANNER_BIN):
        # Recompile if source is newer
        if os.path.getmtime(SCANNER_SRC) <= os.path.getmtime(SCANNER_BIN):
            return True

    print("Compiling memory scanner...")
    r = subprocess.run(
        ["cc", "-O2", "-o", SCANNER_BIN, SCANNER_SRC, "-framework", "Foundation"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(f"Compilation failed:\n{r.stderr}")
        return False
    print("Scanner compiled.")
    return True


def extract_keys(db_dir, keys_file):
    """Run the memory scanner to extract encryption keys."""
    if not ensure_scanner():
        return False

    print("Extracting keys from WeChat process memory (needs sudo)...")
    r = subprocess.run(["sudo", SCANNER_BIN], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"Scanner failed:\n{r.stderr}")
        return False

    print(r.stdout)

    # The scanner writes all_keys.json in cwd; move if needed
    cwd_keys = os.path.join(os.getcwd(), "all_keys.json")
    if os.path.exists(cwd_keys) and os.path.abspath(cwd_keys) != os.path.abspath(keys_file):
        os.rename(cwd_keys, keys_file)

    if not os.path.exists(keys_file):
        print("No keys file produced. Is WeChat running and logged in?")
        return False

    with open(keys_file) as f:
        keys = json.load(f)
    print(f"Extracted {len(keys)} keys.\n")
    return True


def main():
    parser = argparse.ArgumentParser(description="WeChat macOS Chat History Decryptor")
    parser.add_argument("--export", metavar="ID", help="Export chat for a contact (alias, wxid, or nickname)")
    parser.add_argument("--keys-only", action="store_true", help="Only extract encryption keys")
    parser.add_argument("--decrypt-only", action="store_true", help="Only decrypt databases (keys must exist)")
    parser.add_argument("--list-chats", action="store_true", help="List all contacts with chats")
    parser.add_argument("--db-dir", help="WeChat db_storage path (auto-detected if omitted)")
    parser.add_argument("--out-dir", default=os.path.join(SCRIPT_DIR, "decrypted"), help="Decrypted DB output dir")
    parser.add_argument("--keys-file", default=os.path.join(SCRIPT_DIR, "all_keys.json"), help="Keys JSON file path")
    args = parser.parse_args()

    db_dir = args.db_dir or find_db_dir()
    if not db_dir:
        print("Could not find WeChat data directory.")
        print("Specify it with --db-dir /path/to/db_storage")
        sys.exit(1)
    print(f"WeChat data: {db_dir}")

    keys_file = args.keys_file
    out_dir = args.out_dir

    # Step 1: Extract keys
    if args.keys_only:
        extract_keys(db_dir, keys_file)
        return

    if not args.decrypt_only and not args.list_chats and not args.export:
        # Full pipeline
        if not os.path.exists(keys_file):
            if not extract_keys(db_dir, keys_file):
                sys.exit(1)

    # Step 2: Decrypt
    if not args.list_chats and not args.export:
        if not os.path.exists(keys_file):
            print(f"Keys file not found: {keys_file}")
            print("Run with --keys-only first, or without flags for full pipeline.")
            sys.exit(1)

        from decrypt import decrypt_all
        decrypt_all(db_dir, keys_file, out_dir)
        return

    # Step 3: List or export
    if not os.path.isdir(out_dir):
        print(f"Decrypted databases not found at {out_dir}")
        print("Run decryption first (python main.py)")
        sys.exit(1)

    from export import list_contacts, export_chat

    if args.list_chats:
        contacts = list_contacts(out_dir)
        for c in contacts:
            alias = f" @{c['alias']}" if c["alias"] else ""
            print(f"  {c['username']}{alias} - {c['display']}")
        print(f"\n{len(contacts)} contacts")
        return

    if args.export:
        export_chat(out_dir, args.export)


if __name__ == "__main__":
    main()
