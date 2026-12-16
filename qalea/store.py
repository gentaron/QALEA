import hashlib
import json
import os
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path

from .core import anomaly, check, extract


class Unavailable(Exception):
    pass


def ledger_path():
    default = Path.home() / ".qalea" / "measurements.sqlite3"
    path = Path(os.getenv("QALEA_DB", str(default))).expanduser().absolute()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent == default.parent:
        os.chmod(path.parent, 0o700)
    parent = os.stat(path.parent)
    if parent.st_mode & 0o002 and not parent.st_mode & 0o1000:
        raise PermissionError("ledger directory is world-writable")
    # Refuse symlinks and foreign files; force owner-only permissions every open.
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise PermissionError("ledger must be a regular file owned by this user")
        if info.st_mode & 0o077:
            os.fchmod(fd, 0o600)
    finally:
        os.close(fd)
    return path


@contextmanager
def transaction():
    path = ledger_path()
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        # Journals inherit the database file mode (owner-only).
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS batches(
        id TEXT PRIMARY KEY, job TEXT UNIQUE, created REAL NOT NULL, calibration TEXT, qubit TEXT,
        state TEXT NOT NULL, raw TEXT, digest TEXT UNIQUE, report TEXT, k INTEGER, seed TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS blocks(
        batch TEXT REFERENCES batches(id), idx INTEGER, value TEXT UNIQUE NOT NULL, used REAL,
        PRIMARY KEY(batch,idx))""")
        db.execute("""CREATE TABLE IF NOT EXISTS fragments(batch TEXT, idx INTEGER, offset INTEGER,
        PRIMARY KEY(batch,idx),FOREIGN KEY(batch,idx) REFERENCES blocks(batch,idx))""")
        yield db
        db.commit()
    finally:
        db.close()


def reserve(b, cal, q):
    with transaction() as db:
        if db.execute("SELECT 1 FROM batches WHERE state='pending'").fetchone():
            raise ValueError("unresolved submission; reconcile before sending")
        db.execute(
            "INSERT INTO batches(id,created,calibration,qubit,state) VALUES (?,?,?,?,'pending')",
            (b, time.time(), cal, q),
        )


def attach(b, job):
    with transaction() as db:
        if (
            db.execute(
                "UPDATE batches SET job=? WHERE id=? AND state='pending' AND job IS NULL",
                (job, b),
            ).rowcount
            != 1
        ):
            raise ValueError("invalid reservation")


def pending(b):
    with transaction() as db:
        row = db.execute(
            "SELECT * FROM batches WHERE id=? AND state='pending'", (b,)
        ).fetchone()
        if not row or not row["job"]:
            raise ValueError(
                "missing job ID; check IQM dashboard, never retry submission"
            )
        return dict(row)


def record(b, job, bits):
    from .parallel import screen

    digest = hashlib.sha256(bits.encode()).hexdigest()
    with transaction() as db:
        row = db.execute(
            "SELECT qubit FROM batches WHERE id=? AND job=? AND state='pending'",
            (b, job),
        ).fetchone()
        if not row:
            raise ValueError("unexpected receipt")
        joint = "," in row[0]
        report = screen(bits, row[0].split(",")) if joint else check(bits)
        history = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT report FROM batches WHERE qubit=? AND state='released' ORDER BY created DESC LIMIT 512",
                (row[0],),
            )
        ]
        score = None if joint else anomaly(history, report)
        report.update(ai_score=score, baseline_batches=len(history))
        state = (
            "review"
            if report["passed"] and (score is None or score >= 0)
            else "quarantined"
        )
        if joint and state == "review":
            state = "research"
        db.execute(
            "UPDATE batches SET raw=?,digest=?,report=?,state=? WHERE id=?",
            (bits, digest, json.dumps(report), state, b),
        )
    return dict(batch=b, state=state, **report)


def release(b, k):
    with transaction() as db:
        r = db.execute(
            "SELECT raw,digest FROM batches WHERE id=? AND state='review' AND job IS NOT NULL",
            (b,),
        ).fetchone()
        if not r or hashlib.sha256(r[0].encode()).hexdigest() != r[1]:
            raise ValueError("batch unavailable or altered")
        seed, blocks = extract(r[0], k)
        db.executemany(
            "INSERT INTO blocks(batch,idx,value) VALUES(?,?,?)",
            [(b, i, v) for i, v in enumerate(blocks)],
        )
        db.execute(
            "UPDATE batches SET state='released',k=?,seed=? WHERE id=?", (k, seed, b)
        )
    return len(blocks)


def status():
    with transaction() as db:
        return dict(
            research_only=True,
            remaining_partial_uint24=db.execute(
                "SELECT coalesce(sum((120-offset)/24),0) FROM fragments"
            ).fetchone()[0],
            available_blocks=db.execute(
                "SELECT count(*) FROM blocks WHERE used IS NULL"
            ).fetchone()[0],
            batches=dict(
                db.execute("SELECT state,count(*) FROM batches GROUP BY state")
            ),
        )


def reports():
    with transaction() as db:
        return [
            dict(
                id=r["id"],
                job=r["job"],
                device="garnet",
                qubit=r["qubit"],
                created=r["created"],
                calibration=r["calibration"],
                state=r["state"],
                sha256=r["digest"],
                assumed_min_entropy=r["k"],
                health=json.loads(r["report"]) if r["report"] else None,
            )
            for r in db.execute("SELECT * FROM batches ORDER BY created DESC LIMIT 100")
        ]


def take():
    with transaction() as db:
        r = db.execute("""SELECT b.batch,b.idx,b.value,a.k FROM blocks b JOIN batches a ON a.id=b.batch
        WHERE b.used IS NULL AND a.state='released' ORDER BY a.created,b.idx LIMIT 1""").fetchone()
        if not r:
            raise Unavailable("empty")
        db.execute(
            "UPDATE blocks SET used=? WHERE batch=? AND idx=? AND used IS NULL",
            (time.time(), r[0], r[1]),
        )
        return dict(
            batch=r[0],
            index=r[1],
            hex=r[2],
            assumed_min_entropy=r[3],
            bits=128,
            research_only=True,
            extractor="toeplitz-v1",
        )


def take24():
    # Reserve a full block once. Five non-overlapping 24-bit slices, 8 bits discarded.
    with transaction() as db:
        r = db.execute("""SELECT b.batch,b.idx,b.value,f.offset FROM fragments f JOIN blocks b USING(batch,idx)
              WHERE f.offset<120 ORDER BY b.batch,b.idx LIMIT 1""").fetchone()
        if not r:
            r = db.execute("""SELECT b.batch,b.idx,b.value,0 FROM blocks b JOIN batches a ON b.batch=a.id
            WHERE b.used IS NULL AND a.state='released' ORDER BY a.created,b.idx LIMIT 1""").fetchone()
            if not r:
                raise Unavailable("empty")
            db.execute(
                "UPDATE blocks SET used=? WHERE batch=? AND idx=?",
                (time.time(), r[0], r[1]),
            )
            db.execute("INSERT INTO fragments VALUES(?,?,0)", (r[0], r[1]))
        db.execute(
            "UPDATE fragments SET offset=offset+24 WHERE batch=? AND idx=?",
            (r[0], r[1]),
        )
        return dict(
            batch=r[0],
            index=r[1],
            offset=r[3],
            bits=24,
            research_only=True,
            value=int(r[2][r[3] // 4 : r[3] // 4 + 6], 16),
        )
