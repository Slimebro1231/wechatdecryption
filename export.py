"""
Export chat history from decrypted WeChat databases.
"""
import hashlib
import json
import os
import sqlite3
from datetime import datetime

import zstandard

MSG_TYPES = {
    1: "text", 3: "image", 34: "voice", 42: "contact_card", 43: "video",
    47: "sticker", 48: "location", 49: "link/file", 50: "voip",
    10000: "system", 10002: "revoke",
}


def _decompress(data):
    if not data:
        return ""
    try:
        if isinstance(data, str):
            data = data.encode("latin-1")
        return zstandard.ZstdDecompressor().decompress(data).decode("utf-8", errors="replace")
    except Exception:
        return f"[compressed: {len(data)} bytes]"


def list_contacts(decrypted_dir):
    """List all contacts with message counts."""
    contact_db = os.path.join(decrypted_dir, "contact", "contact.db")
    if not os.path.exists(contact_db):
        print("No contact database found.")
        return []

    conn = sqlite3.connect(contact_db)
    rows = conn.execute(
        "SELECT username, alias, nick_name, remark FROM contact "
        "WHERE username NOT LIKE 'gh_%' AND username NOT LIKE '%@chatroom' "
        "ORDER BY nick_name"
    ).fetchall()
    conn.close()

    contacts = []
    for username, alias, nick_name, remark in rows:
        display = nick_name or alias or username
        if remark:
            display += f" ({remark})"
        contacts.append({"username": username, "alias": alias or "",
                         "nick_name": nick_name or "", "remark": remark or "",
                         "display": display})
    return contacts


def find_contact(decrypted_dir, query):
    """Find a contact by wxid, alias, or nickname."""
    contact_db = os.path.join(decrypted_dir, "contact", "contact.db")
    if not os.path.exists(contact_db):
        return None

    conn = sqlite3.connect(contact_db)
    row = conn.execute(
        "SELECT username, alias, nick_name, remark FROM contact "
        "WHERE username=? OR alias=? OR nick_name=? LIMIT 1",
        (query, query, query),
    ).fetchone()
    conn.close()

    if row:
        return {"username": row[0], "alias": row[1] or "", "nick_name": row[2] or "",
                "remark": row[3] or ""}
    return None


def export_chat(decrypted_dir, contact_id, output_dir=None):
    """Export chat history for a contact. Returns path to exported JSON."""
    contact = find_contact(decrypted_dir, contact_id)
    if not contact:
        print(f"Contact '{contact_id}' not found.")
        return None

    wxid = contact["username"]
    display = contact["nick_name"] or contact["alias"] or wxid
    print(f"Exporting chat with {display} ({wxid})")

    # Message table name is MD5 of the wxid
    table_hash = hashlib.md5(wxid.encode()).hexdigest()
    table_name = f"Msg_{table_hash}"

    # Collect messages from all message DBs
    all_messages = []
    msg_dir = os.path.join(decrypted_dir, "message")
    if not os.path.isdir(msg_dir):
        print("No message directory found.")
        return None

    for fname in sorted(os.listdir(msg_dir)):
        if not fname.startswith("message_") or not fname.endswith(".db"):
            continue
        if "fts" in fname or "resource" in fname or "media" in fname:
            continue

        db_path = os.path.join(msg_dir, fname)
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"SELECT local_id, local_type, create_time, sort_seq, "
                f"message_content, compress_content, WCDB_CT_message_content "
                f"FROM [{table_name}] ORDER BY sort_seq ASC"
            ).fetchall()
            conn.close()

            for row in rows:
                content = row["message_content"] or ""
                ct_flag = row["WCDB_CT_message_content"] or 0
                if ct_flag == 4:
                    content = _decompress(row["compress_content"] or content)
                if isinstance(content, bytes):
                    content = content.decode("utf-8", errors="replace")

                ts = row["create_time"]
                try:
                    time_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
                except Exception:
                    time_str = str(ts)

                all_messages.append({
                    "id": row["local_id"],
                    "type": MSG_TYPES.get(row["local_type"], f"type_{row['local_type']}"),
                    "type_id": row["local_type"],
                    "time": time_str,
                    "timestamp": ts,
                    "content": content,
                })
            print(f"  {fname}: {len(rows)} messages")
        except Exception:
            continue

    # Deduplicate and sort
    all_messages.sort(key=lambda m: m["timestamp"])
    seen = set()
    unique = []
    for m in all_messages:
        key = (m["timestamp"], m["content"][:50] if m["content"] else "")
        if key not in seen:
            seen.add(key)
            unique.append(m)

    print(f"Total: {len(unique)} unique messages")

    # Write output
    out = output_dir or os.getcwd()
    os.makedirs(out, exist_ok=True)
    safe_name = contact_id.replace("/", "_")

    json_path = os.path.join(out, f"chat_{safe_name}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(unique, f, ensure_ascii=False, indent=2)

    txt_path = os.path.join(out, f"chat_{safe_name}.txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(f"Chat with {display} ({wxid})\n")
        f.write(f"Exported {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Messages: {len(unique)}\n{'=' * 60}\n\n")
        for m in unique:
            tag = f" [{m['type']}]" if m["type"] != "text" else ""
            c = m["content"]
            if c and len(c) > 500 and c.strip().startswith("<"):
                c = c[:200] + "... [XML truncated]"
            f.write(f"[{m['time']}]{tag}\n{c}\n\n")

    print(f"Saved: {json_path}")
    print(f"Saved: {txt_path}")
    return json_path
