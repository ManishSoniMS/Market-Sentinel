#!/usr/bin/env python3
"""
State portability — makes your data survive the device it lives on.

  state.py dump      DBs + lessons -> state/ as text (portfolio encrypted)
  state.py restore   state/ -> live DBs (refuses to clobber newer data)
  state.py status    what exists locally vs in state/
  state.py telegram  send the encrypted dumps to your own chat as files

Why text dumps and not the .db files?
  A live SQLite file copied mid-write is a corrupted SQLite file. Dumps are
  atomic, diffable in git (you can see exactly which calls changed), and
  restore identically on any machine.

Encryption
  portfolio.sql is encrypted with AES-256 (openssl, PBKDF2 200k iterations)
  using STATE_PASSPHRASE from .env, which is NEVER synced.
  ⚠️  Lose that passphrase and the backup is unrecoverable. Keep it in a
  password manager AND on paper.
"""
import datetime as dt
import os
import shutil
import sqlite3
import subprocess
import sys

import requests
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
STATE = os.path.join(ROOT, "state")
load_dotenv(os.path.join(ROOT, ".env"))

PASSPHRASE = os.environ.get("STATE_PASSPHRASE", "")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")

# (db file, dump name, encrypt?)
ARTIFACTS = [
    ("calls.db", "calls.sql", False),        # track record: plain, diffable
    ("portfolio.db", "portfolio.sql", True),  # holdings: encrypted
    # Peak-value history cannot be reconstructed later; losing it loses
    # your Schedule FA figures.
    ("compliance.db", "compliance.sql", True),
]
PLAIN_FILES = ["lessons.md", "funnel.jsonl", "ipo_log.jsonl"]


def _openssl(args: list, data: bytes) -> bytes:
    p = subprocess.run(args, input=data, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode()[:300])
    return p.stdout


def encrypt(data: bytes) -> bytes:
    if not PASSPHRASE:
        raise RuntimeError(
            "STATE_PASSPHRASE missing from .env — refusing to write an "
            "unencrypted portfolio dump.")
    return _openssl(["openssl", "enc", "-aes-256-cbc", "-pbkdf2",
                     "-iter", "200000", "-salt",
                     "-pass", f"pass:{PASSPHRASE}"], data)


def decrypt(data: bytes) -> bytes:
    if not PASSPHRASE:
        raise RuntimeError("STATE_PASSPHRASE missing from .env")
    return _openssl(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2",
                     "-iter", "200000",
                     "-pass", f"pass:{PASSPHRASE}"], data)


def row_counts(db_path: str) -> dict:
    if not os.path.exists(db_path):
        return {}
    out = {}
    try:
        conn = sqlite3.connect(db_path)
        for (t,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"):
            out[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        conn.close()
    except Exception:  # noqa: BLE001
        pass
    return out


# ------------------------------------------------------------------ dump
def dump() -> None:
    os.makedirs(STATE, exist_ok=True)
    manifest = [f"# Market Sentinel state — {dt.datetime.now().isoformat(timespec='seconds')}",
                f"# device: {os.uname().nodename}"]
    for db_name, out_name, enc in ARTIFACTS:
        src = os.path.join(DATA, db_name)
        if not os.path.exists(src):
            print(f"[state] {db_name} not present, skipping")
            continue
        conn = sqlite3.connect(src)
        sql = "\n".join(conn.iterdump()).encode()
        conn.close()
        target = os.path.join(STATE, out_name + (".enc" if enc else ""))
        payload = encrypt(sql) if enc else sql
        with open(target, "wb") as f:
            f.write(payload)
        counts = row_counts(src)
        manifest.append(f"{out_name}: {counts} "
                        f"({'encrypted' if enc else 'plain'})")
        print(f"[state] dumped {db_name} -> {os.path.basename(target)} "
              f"{counts}")
    for name in PLAIN_FILES:
        src = os.path.join(DATA, name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(STATE, name))
            print(f"[state] copied {name}")
    with open(os.path.join(STATE, "MANIFEST.txt"), "w") as f:
        f.write("\n".join(manifest) + "\n")


# --------------------------------------------------------------- restore
def restore(force: bool = False) -> None:
    for db_name, out_name, enc in ARTIFACTS:
        src = os.path.join(STATE, out_name + (".enc" if enc else ""))
        dst = os.path.join(DATA, db_name)
        if not os.path.exists(src):
            print(f"[state] no dump for {db_name}, skipping")
            continue
        with open(src, "rb") as f:
            payload = f.read()
        try:
            sql = (decrypt(payload) if enc else payload).decode()
        except Exception as e:  # noqa: BLE001
            print(f"[state] ❌ cannot read {os.path.basename(src)}: {e}")
            print("[state]    Wrong STATE_PASSPHRASE? The dump is unusable "
                  "without the exact passphrase used to create it.")
            sys.exit(1)

        # safety: never silently clobber a database with MORE data
        if os.path.exists(dst) and not force:
            live = sum(row_counts(dst).values())
            tmp = os.path.join(DATA, f".probe_{db_name}")
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
                probe = sqlite3.connect(tmp)
                probe.executescript(sql)
                probe.commit()
                probe.close()
                incoming = sum(row_counts(tmp).values())
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
            if live > incoming:
                print(f"[state] ⚠️  REFUSING to restore {db_name}: local has "
                      f"{live} rows, dump has {incoming}. Local data is "
                      f"newer/richer.")
                print("[state]    Use --force only if you are certain.")
                continue
            backup = dst + ".bak"
            shutil.copy2(dst, backup)
            print(f"[state] backed up existing {db_name} -> {db_name}.bak")

        os.makedirs(DATA, exist_ok=True)
        if os.path.exists(dst):
            os.remove(dst)
        conn = sqlite3.connect(dst)
        conn.executescript(sql)
        conn.commit()
        conn.close()
        print(f"[state] restored {db_name} {row_counts(dst)}")
    for name in PLAIN_FILES:
        src = os.path.join(STATE, name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(DATA, name))
            print(f"[state] restored {name}")


# ---------------------------------------------------------------- status
def status() -> None:
    print("=" * 56)
    print("LOCAL DATABASES")
    for db_name, _, _ in ARTIFACTS:
        p = os.path.join(DATA, db_name)
        print(f"  {db_name:<16} "
              + (f"{row_counts(p)}" if os.path.exists(p) else "— absent —"))
    print("\nSTATE DUMPS (what git carries)")
    if os.path.isdir(STATE):
        for f in sorted(os.listdir(STATE)):
            fp = os.path.join(STATE, f)
            age = (dt.datetime.now()
                   - dt.datetime.fromtimestamp(os.path.getmtime(fp)))
            print(f"  {f:<20} {os.path.getsize(fp):>8,} bytes  "
                  f"{age.days}d {age.seconds//3600}h old")
    else:
        print("  — no state/ directory yet, run: state.py dump")
    role = device_role()
    print(f"\nDevice role: {role.upper()}"
          + ("  (may push to git)" if role == "writer"
             else "  (restore-only, will NOT push)"))
    print(f"Passphrase set: {'yes' if PASSPHRASE else 'NO — encryption unavailable'}")
    print("=" * 56)


def device_role() -> str:
    p = os.path.join(DATA, "device_role")
    if os.path.exists(p):
        return open(p).read().strip().lower() or "reader"
    return os.environ.get("DEVICE_ROLE", "reader").lower()


# -------------------------------------------------------- telegram backup
def telegram_backup() -> None:
    if not TOKEN or not CHAT:
        print("[state] telegram creds missing; skipping backup send")
        return
    sent = 0
    for f in ("calls.sql", "portfolio.sql.enc", "lessons.md", "funnel.jsonl"):
        fp = os.path.join(STATE, f)
        if not os.path.exists(fp):
            continue
        try:
            with open(fp, "rb") as fh:
                r = requests.post(
                    f"https://api.telegram.org/bot{TOKEN}/sendDocument",
                    data={"chat_id": CHAT,
                          "caption": f"🗄 Market Sentinel backup — {f} "
                                     f"({dt.date.today().isoformat()})"},
                    files={"document": (f, fh)}, timeout=90)
            if r.ok:
                sent += 1
            else:
                print(f"[state] telegram backup failed for {f}: "
                      f"{r.text[:200]}")
        except Exception as e:  # noqa: BLE001
            print(f"[state] telegram backup error for {f}: {e}")
    print(f"[state] telegram backup: {sent} file(s) sent")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "dump":
        dump()
    elif cmd == "restore":
        restore(force="--force" in sys.argv)
    elif cmd == "telegram":
        telegram_backup()
    else:
        status()
