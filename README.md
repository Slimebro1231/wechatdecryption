# WeChat macOS Chat History Decryptor

Extract and decrypt WeChat 4.x chat history on macOS.

Scans WeChat's process memory for SQLCipher encryption keys, decrypts the databases, and exports chat history as JSON/text.

## Prerequisites

- macOS (ARM64 or x86_64)
- WeChat 4.x running and logged in
- Python 3.9+ with `pip install pycryptodome zstandard`
- Xcode Command Line Tools (`xcode-select --install`)
- sudo access

## Quick Start

```bash
# 1. Ad-hoc sign WeChat (strips hardened runtime so we can read process memory)
sudo codesign --force --deep --sign - /Applications/WeChat.app

# 2. Relaunch WeChat and log in

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run full pipeline (extract keys + decrypt all databases)
python main.py

# 5. List available chats
python main.py --list-chats

# 6. Export a specific chat
python main.py --export izzxy0721
```

## Usage

```
python main.py                      # full pipeline
python main.py --export <id>        # export chat by alias, wxid, or nickname
python main.py --list-chats         # list contacts
python main.py --keys-only          # just extract keys
python main.py --decrypt-only       # just decrypt (keys must exist)
```

## How It Works

1. **Key extraction** (`find_all_keys_macos.c`): Attaches to the running WeChat process via `task_for_pid`, scans memory for SQLCipher raw keys in `x'<key><salt>'` format, validates against database file salts.

2. **Decryption** (`decrypt.py`): For each encrypted `.db` file, derives the HMAC key via PBKDF2-SHA512, verifies page integrity, then decrypts all pages with AES-256-CBC.

3. **Export** (`export.py`): Queries decrypted SQLite databases, decompresses zstandard-compressed messages, and outputs JSON + human-readable text.

## Notes

- Re-signing WeChat is required because macOS blocks `task_for_pid` on hardened-runtime apps. Reinstall WeChat from the App Store to restore the original signature when done.
- The memory scanner must run as root (`sudo`).
- Keys are unique per database and per account session.

## Credits

Key extraction based on [ylytdeng/wechat-decrypt](https://github.com/ylytdeng/wechat-decrypt).
