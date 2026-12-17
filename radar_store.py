#!/usr/bin/env python3
"""
Egypt Opportunity Radar v6.0 — Unified Storage Layer (PgStore + JsonStore fallback)

- JsonStore: exact v5 behavior on history.json & reminder_log.json (Python stdlib only).
- PgStore: PostgreSQL + pgvector primary store using psycopg3; atomically regenerates
  history.json mirror after every write and reconciles offline JSON edits via
  Last-Writer-Wins (`sync_from_json`).
- get_store(): honors RADAR_STORAGE=pg|json|auto (default auto). Falls back cleanly
  to JsonStore with a warning if Postgres is unreachable or psycopg is unavailable.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import warnings
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

CAIRO_TZ = ZoneInfo("Africa/Cairo")
STATE_DIR = Path(__file__).resolve().parent
HISTORY_FILE = STATE_DIR / "history.json"
REMINDER_LOG_FILE = STATE_DIR / "reminder_log.json"
PROFILE_FILE = STATE_DIR / "profile.json"
NOTIFY_ENV_FILE = STATE_DIR / "notify.env"
ENV_FILE = STATE_DIR / ".env"

VALID_USER_STATUSES = {"none", "saved", "applied", "dismissed"}

DEDICATED_OPP_KEYS = {
    "id", "canonical_url", "url", "title", "org", "deadline", "status", "review_state",
    "vertical", "track", "track_fit", "location", "eligibility_flags", "eligibility_level",
    "eligibility_notes", "team_requirement", "stage_requirement", "benefits", "why_it_fits",
    "brief", "sources", "attribution", "fit_score", "owner_fit_bucket", "owner_blocker_tag",
    "first_seen", "last_seen", "missed_runs", "closed_on", "previous_deadline", "published_at",
    "user_status", "user_notes", "user_updated_at",
}


def load_env_files() -> dict[str, str]:
    vals: dict[str, str] = {}
    for p in (ENV_FILE, NOTIFY_ENV_FILE):
        if p.exists():
            try:
                for line in p.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    vals[k] = v
                    os.environ.setdefault(k, v)
            except Exception:
                pass
    return vals


def _parse_iso_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    if text.lower() in {"rolling", "ongoing", "open", "tbd", "unknown", ""}:
        return None
    m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=CAIRO_TZ)
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=CAIRO_TZ)
    except Exception:
        return None


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


class Store(Protocol):
    backend_name: str

    def load_history(self) -> dict[str, Any]: ...
    def save_history(self, data: dict[str, Any]) -> None: ...
    def set_user_state(
        self,
        opp_id: str,
        status: str | None = None,
        note: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any] | None: ...
    def bulk_sync_user_state(
        self,
        statuses: dict[str, str],
        notes: dict[str, str],
        user_id: str | None = None,
    ) -> int: ...
    def get_user_state_map(self, user_id: str | None = None) -> tuple[dict[str, str], dict[str, str]]: ...
    def reminder_sent(self, opp_id: str, deadline: str, days_before: int, user_id: str | None = None) -> bool: ...
    def mark_reminder(self, opp_id: str, deadline: str, days_before: int, user_id: str | None = None) -> None: ...
    def delete_opportunity(self, opp_id: str) -> bool: ...
    def export_history_json(self, out_path: Path | None = None) -> dict[str, Any]: ...
    def sync_from_json(self) -> int: ...
    def record_run(self, started_at: datetime, finished_at: datetime, stats: dict[str, Any], source_health: list[dict[str, Any]]) -> int | None: ...
    def get_approved_scout_candidates(self) -> list[dict[str, Any]]: ...
    def mark_scout_merged(self, scout_ids: list[int], opp_id: str | None = None) -> None: ...


class JsonStore:
    backend_name = "json"

    def __init__(self, history_path: Path | None = None, reminder_path: Path | None = None) -> None:
        self.history_path = history_path or HISTORY_FILE
        self.reminder_path = reminder_path or REMINDER_LOG_FILE

    def load_history(self) -> dict[str, Any]:
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.history_path.exists():
            return {"schema_version": 4, "last_run": "", "opportunities": {}}
        try:
            data = json.loads(self.history_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"schema_version": 4, "last_run": "", "opportunities": {}}
            data.setdefault("schema_version", 4)
            data.setdefault("last_run", "")
            data.setdefault("opportunities", {})
            return data
        except Exception as exc:
            backup = self.history_path.with_suffix(".corrupt.bak")
            self.history_path.replace(backup)
            print(f"[warn] history.json was unreadable ({exc}); backed up to {backup}", file=sys.stderr)
            return {"schema_version": 4, "last_run": "", "opportunities": {}}

    def save_history(self, data: dict[str, Any]) -> None:
        data.setdefault("schema_version", 4)
        _atomic_write_json(self.history_path, data)

    def set_user_state(
        self,
        opp_id: str,
        status: str | None = None,
        note: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any] | None:
        hist = self.load_history()
        opps = hist.get("opportunities", {})
        rec = opps.get(opp_id)
        if rec is None:
            return None
        now_iso = datetime.now(CAIRO_TZ).isoformat()
        if status is not None and status in VALID_USER_STATUSES:
            rec["user_status"] = status
        if note is not None:
            rec["user_notes"] = str(note)[:1000]
        rec["user_updated_at"] = now_iso
        self.save_history(hist)
        return {
            "id": opp_id,
            "status": rec.get("user_status", "none"),
            "note": rec.get("user_notes", ""),
            "saved_at": now_iso,
        }

    def bulk_sync_user_state(
        self,
        statuses: dict[str, str],
        notes: dict[str, str],
        user_id: str | None = None,
    ) -> int:
        hist = self.load_history()
        opps = hist.get("opportunities", {})
        now_iso = datetime.now(CAIRO_TZ).isoformat()
        updated = 0
        for oid, st in (statuses or {}).items():
            if oid in opps and st in VALID_USER_STATUSES:
                opps[oid]["user_status"] = st
                opps[oid]["user_updated_at"] = now_iso
                updated += 1
        for oid, nt in (notes or {}).items():
            if oid in opps and isinstance(nt, str):
                opps[oid]["user_notes"] = nt[:1000]
                opps[oid]["user_updated_at"] = now_iso
                updated += 1
        if updated > 0:
            self.save_history(hist)
        return updated

    def get_user_state_map(self, user_id: str | None = None) -> tuple[dict[str, str], dict[str, str]]:
        hist = self.load_history()
        statuses: dict[str, str] = {}
        notes: dict[str, str] = {}
        for oid, rec in hist.get("opportunities", {}).items():
            st = rec.get("user_status", "none")
            if st in {"saved", "applied", "dismissed"}:
                statuses[oid] = st
            nt = str(rec.get("user_notes", "") or "").strip()
            if nt:
                notes[oid] = nt
        return statuses, notes

    def _load_rem_log(self) -> dict[str, str]:
        if not self.reminder_path.exists():
            return {}
        try:
            d = json.loads(self.reminder_path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def reminder_sent(self, opp_id: str, deadline: str, days_before: int, user_id: str | None = None) -> bool:
        key = f"{opp_id}:{deadline}:d{days_before}"
        return key in self._load_rem_log()

    def mark_reminder(self, opp_id: str, deadline: str, days_before: int, user_id: str | None = None) -> None:
        log = self._load_rem_log()
        key = f"{opp_id}:{deadline}:d{days_before}"
        log[key] = datetime.now(CAIRO_TZ).isoformat()
        _atomic_write_json(self.reminder_path, log)

    def delete_opportunity(self, opp_id: str) -> bool:
        hist = self.load_history()
        if opp_id in hist.get("opportunities", {}):
            del hist["opportunities"][opp_id]
            self.save_history(hist)
            return True
        return False

    def export_history_json(self, out_path: Path | None = None) -> dict[str, Any]:
        hist = self.load_history()
        if out_path is not None and out_path != self.history_path:
            _atomic_write_json(out_path, hist)
        return hist

    def sync_from_json(self) -> int:
        return 0

    def record_run(
        self,
        started_at: datetime,
        finished_at: datetime,
        stats: dict[str, Any],
        source_health: list[dict[str, Any]],
    ) -> int | None:
        return None

    def get_approved_scout_candidates(self) -> list[dict[str, Any]]:
        return []

    def mark_scout_merged(self, scout_ids: list[int], opp_id: str | None = None) -> None:
        return None


def _opp_record_to_row(oid: str, rec: dict[str, Any]) -> dict[str, Any]:
    """Split a history/enriched opportunity dict into dedicated PG columns + lossless extra jsonb."""
    clean = dict(rec)
    # Normalize legacy rejected_reason -> rejection_reason
    if "rejected_reason" in clean and "rejection_reason" not in clean:
        clean["rejection_reason"] = clean.pop("rejected_reason")
    else:
        clean.pop("rejected_reason", None)

    flags = clean.get("eligibility_flags") if isinstance(clean.get("eligibility_flags"), dict) else {}
    govs = flags.get("governorate") if isinstance(flags.get("governorate"), list) else []
    govs = [str(g).strip() for g in govs if g]

    sources = clean.get("sources") if isinstance(clean.get("sources"), list) else []
    if not sources and clean.get("source"):
        sources = [str(clean["source"])]

    dl_raw = str(clean.get("deadline", "") or "")
    dl_date = _parse_iso_date(dl_raw)

    extra = {k: v for k, v in clean.items() if k not in DEDICATED_OPP_KEYS}
    # Preserve whether user_status/user_notes keys existed on this record for exact mirror roundtrip
    if "user_status" in clean:
        extra["_has_user_fields"] = True
    if "user_updated_at" in clean:
        extra["_has_user_updated_at"] = True
    if "deadline" in clean:
        extra["_has_deadline"] = True
    if "fit_score" in clean:
        extra["_has_fit_score"] = True

    fit_raw = clean.get("fit_score")
    fit_int = int(round(float(fit_raw))) if isinstance(fit_raw, (int, float)) else None

    src_tier = flags.get("source_tier")
    if isinstance(src_tier, str) and src_tier.isdigit():
        src_tier = int(src_tier)
    elif not isinstance(src_tier, int):
        src_tier = None

    return {
        "id": oid,
        "canonical_url": str(clean.get("canonical_url") or ""),
        "url": str(clean.get("url") or ""),
        "title": str(clean.get("title") or oid),
        "org": str(clean.get("org") or ""),
        "deadline_raw": dl_raw,
        "deadline": dl_date,
        "status": str(clean.get("status") or "open") if clean.get("status") in {"open", "rejected", "expired", "closed"} else "open",
        "review_state": str(clean.get("review_state") or "approved") if clean.get("review_state") in {"pending", "approved", "rejected"} else "approved",
        "vertical": str(clean.get("vertical") or ""),
        "track": str(clean.get("track") or ""),
        "track_fit": str(clean.get("track_fit") or ""),
        "location": str(clean.get("location") or ""),
        "undergrad": flags.get("undergrad") if isinstance(flags.get("undergrad"), bool) else None,
        "fresh_grad": flags.get("fresh_grad") if isinstance(flags.get("fresh_grad"), bool) else None,
        "requires_company": flags.get("requires_company") if isinstance(flags.get("requires_company"), bool) else None,
        "is_online": flags.get("is_online") if isinstance(flags.get("is_online"), bool) else None,
        "is_free": flags.get("is_free") if isinstance(flags.get("is_free"), bool) else None,
        "governorate": govs,
        "source_tier": src_tier,
        "flag_track": str(flags.get("track") or ""),
        "eligibility_level": str(clean.get("eligibility_level") or ""),
        "eligibility_notes": str(clean.get("eligibility_notes") or ""),
        "team_requirement": str(clean.get("team_requirement") or ""),
        "stage_requirement": str(clean.get("stage_requirement") or ""),
        "benefits": str(clean.get("benefits") or ""),
        "why_it_fits": str(clean.get("why_it_fits") or ""),
        "brief": clean.get("brief") if isinstance(clean.get("brief"), dict) else {},
        "extra": extra,
        "sources": [str(s) for s in sources if s],
        "attribution": clean.get("attribution") if isinstance(clean.get("attribution"), (dict, list)) else ({"label": str(clean["attribution"])} if clean.get("attribution") else None),
        "fit_score_owner": fit_int,
        "owner_fit_bucket": str(clean.get("owner_fit_bucket") or "direct"),
        "owner_blocker_tag": str(clean.get("owner_blocker_tag") or ""),
        "first_seen": _parse_iso_date(clean.get("first_seen")),
        "last_seen": _parse_iso_date(clean.get("last_seen")),
        "missed_runs": int(clean.get("missed_runs") or 0),
        "closed_on": _parse_iso_date(clean.get("closed_on")),
        "previous_deadline": clean.get("previous_deadline"),
    }


def _row_to_opp_record(row: dict[str, Any], user_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Reconstruct v5/v6 opportunity dict losslessly from a Postgres row + owner user_state."""
    extra = dict(row.get("extra") or {})
    has_user_fields = bool(extra.pop("_has_user_fields", False))
    has_user_updated_at = bool(extra.pop("_has_user_updated_at", False))
    has_deadline = bool(extra.pop("_has_deadline", bool(row.get("deadline_raw"))))
    has_fit_score = bool(extra.pop("_has_fit_score", row.get("fit_score_owner") is not None))

    rec: dict[str, Any] = {
        "id": row["id"],
        "title": row["title"],
        "org": row["org"],
        "url": row["url"],
        "canonical_url": row["canonical_url"],
        "status": row["status"],
    }
    if has_deadline:
        rec["deadline"] = row["deadline_raw"] or (row["deadline"].isoformat() if row.get("deadline") else "rolling")
    if row.get("track"):
        rec["track"] = row["track"]
    if row.get("track_fit"):
        rec["track_fit"] = row["track_fit"]
    if has_fit_score and row.get("fit_score_owner") is not None:
        rec["fit_score"] = int(row["fit_score_owner"])
    if row.get("location"):
        rec["location"] = row["location"]
    if row.get("eligibility_level"):
        rec["eligibility_level"] = row["eligibility_level"]
    if row.get("eligibility_notes"):
        rec["eligibility_notes"] = row["eligibility_notes"]
    if row.get("team_requirement"):
        rec["team_requirement"] = row["team_requirement"]
    if row.get("stage_requirement"):
        rec["stage_requirement"] = row["stage_requirement"]
    if row.get("benefits"):
        rec["benefits"] = row["benefits"]
    if row.get("why_it_fits"):
        rec["why_it_fits"] = row["why_it_fits"]
    if row.get("vertical"):
        rec["vertical"] = row["vertical"]
    if row.get("review_state") and row["review_state"] != "approved":
        rec["review_state"] = row["review_state"]
    if row.get("first_seen"):
        rec["first_seen"] = row["first_seen"].isoformat() if hasattr(row["first_seen"], "isoformat") else str(row["first_seen"])
    if row.get("last_seen"):
        rec["last_seen"] = row["last_seen"].isoformat() if hasattr(row["last_seen"], "isoformat") else str(row["last_seen"])
    if row.get("status") == "open" or row.get("missed_runs"):
        rec["missed_runs"] = int(row.get("missed_runs") or 0)
    if row.get("closed_on"):
        rec["closed_on"] = row["closed_on"].isoformat() if hasattr(row["closed_on"], "isoformat") else str(row["closed_on"])
    if row.get("previous_deadline"):
        rec["previous_deadline"] = row["previous_deadline"]
    if row.get("brief"):
        rec["brief"] = row["brief"]
    if row.get("sources"):
        rec["sources"] = list(row["sources"])
    if row.get("attribution"):
        rec["attribution"] = row["attribution"]
    if row.get("owner_fit_bucket") and row["owner_fit_bucket"] != "direct":
        rec["owner_fit_bucket"] = row["owner_fit_bucket"]
    if row.get("owner_blocker_tag"):
        rec["owner_blocker_tag"] = row["owner_blocker_tag"]

    # Reconstruct eligibility_flags only if any flag column is populated
    if any(
        row.get(k) is not None
        for k in ("undergrad", "fresh_grad", "requires_company", "is_online", "is_free", "source_tier")
    ) or row.get("governorate") or row.get("flag_track"):
        rec["eligibility_flags"] = {
            "undergrad": row.get("undergrad"),
            "fresh_grad": row.get("fresh_grad"),
            "requires_company": row.get("requires_company"),
            "governorate": list(row.get("governorate") or []),
            "is_online": row.get("is_online"),
            "is_free": row.get("is_free"),
            "source_tier": row.get("source_tier"),
            "track": row.get("flag_track") or "",
        }

    # Merge lossless extra fields
    for k, v in extra.items():
        if k not in rec:
            rec[k] = v

    if user_state is not None:
        rec["user_status"] = user_state.get("status", "none")
        rec["user_notes"] = user_state.get("notes", "")
        if has_user_updated_at and user_state.get("updated_at"):
            ua = user_state["updated_at"]
            rec["user_updated_at"] = ua.astimezone(CAIRO_TZ).isoformat() if hasattr(ua, "astimezone") else str(ua)
    elif has_user_fields or row.get("status") == "open":
        rec.setdefault("user_status", "none")
        rec.setdefault("user_notes", "")

    return rec


class PgStore:
    backend_name = "pg"

    def __init__(self, dsn: str, history_path: Path | None = None) -> None:
        self.dsn = dsn
        self.history_path = history_path or HISTORY_FILE
        self._owner_id: str | None = None

    def _connect(self):
        import psycopg  # type: ignore
        from psycopg.rows import dict_row  # type: ignore

        return psycopg.connect(self.dsn, row_factory=dict_row)

    def _ensure_owner_id(self, conn) -> str:
        if self._owner_id:
            return self._owner_id
        row = conn.execute("SELECT id FROM users WHERE is_owner = true LIMIT 1").fetchone()
        if row:
            self._owner_id = str(row["id"])
            return self._owner_id
        prof = {}
        if PROFILE_FILE.exists():
            try:
                prof = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
            except Exception:
                prof = {}
        env_vals = load_env_files()
        tg_raw = env_vals.get("TELEGRAM_CHAT_ID") or env_vals.get("RADAR_TELEGRAM_CHAT_ID") or ""
        tg_id = int(tg_raw) if tg_raw.strip().lstrip("-").isdigit() else None
        owner_meta = prof.get("owner") if isinstance(prof.get("owner"), dict) else {}
        display = str(owner_meta.get("role") or "Owner")[:120]
        acad = str(owner_meta.get("academic_status") or "undergrad")
        govs = [str(g) for g in (owner_meta.get("preferred_cities") or [])]
        interests = [str(i) for i in (prof.get("interests_scope") or [])]
        created = conn.execute(
            """
            INSERT INTO users (display_name, is_owner, is_admin, telegram_chat_id, academic_status, governorates, interests, profile)
            VALUES (%s, true, true, %s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (display, tg_id, acad, govs, interests, json.dumps(prof, ensure_ascii=False)),
        ).fetchone()
        self._owner_id = str(created["id"])
        return self._owner_id

    def _get_owner_id(self, conn) -> str:
        return self._ensure_owner_id(conn)

    def load_history(self) -> dict[str, Any]:
        with self._connect() as conn:
            owner_id = self._ensure_owner_id(conn)
            meta_row = conn.execute("SELECT value FROM kv_meta WHERE key = 'history_meta'").fetchone()
            meta = dict(meta_row["value"]) if meta_row and isinstance(meta_row["value"], dict) else {}
            schema_ver = int(meta.get("schema_version", 4))
            last_run = str(meta.get("last_run", ""))

            rows = conn.execute("SELECT * FROM opportunities ORDER BY first_seen ASC NULLS LAST, id ASC").fetchall()
            state_rows = conn.execute(
                "SELECT opp_id, status, notes, updated_at FROM user_opportunity_state WHERE user_id = %s",
                (owner_id,),
            ).fetchall()
            states = {r["opp_id"]: r for r in state_rows}

            opps: dict[str, Any] = {}
            for r in rows:
                opps[r["id"]] = _row_to_opp_record(r, states.get(r["id"]))

            return {
                "schema_version": schema_ver,
                "last_run": last_run,
                "opportunities": opps,
            }

    def export_history_json(self, out_path: Path | None = None) -> dict[str, Any]:
        hist = self.load_history()
        _atomic_write_json(out_path or self.history_path, hist)
        return hist

    def save_history(self, data: dict[str, Any]) -> None:
        opps = data.get("opportunities", {})
        schema_ver = int(data.get("schema_version", 4))
        last_run = str(data.get("last_run", ""))

        # Compute embeddings for open items that need them (best-effort)
        open_to_embed: list[tuple[str, dict[str, Any]]] = []
        try:
            import radar_embed as re_mod  # type: ignore
            if re_mod.is_available():
                for oid, rec in opps.items():
                    if isinstance(rec, dict) and rec.get("status") == "open":
                        open_to_embed.append((oid, rec))
        except Exception:
            re_mod = None  # type: ignore

        with self._connect() as conn:
            owner_id = self._ensure_owner_id(conn)
            conn.execute(
                """
                INSERT INTO kv_meta (key, value)
                VALUES ('history_meta', %s::jsonb)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """,
                (json.dumps({"schema_version": schema_ver, "last_run": last_run}),),
            )

            existing_emb_ids: set[str] = set()
            if open_to_embed:
                emb_rows = conn.execute("SELECT id FROM opportunities WHERE embedding IS NOT NULL").fetchall()
                existing_emb_ids = {r["id"] for r in emb_rows}

            new_emb_pairs = [(oid, rec) for oid, rec in open_to_embed if oid not in existing_emb_ids]
            emb_map: dict[str, str] = {}
            if new_emb_pairs and re_mod is not None:
                try:
                    texts = [re_mod.opportunity_embed_text(rec) for _, rec in new_emb_pairs]
                    vecs = re_mod.embed_texts(texts)
                    for (oid, _), vec in zip(new_emb_pairs, vecs):
                        emb_map[oid] = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
                except Exception:
                    pass

            for oid, rec in opps.items():
                if not isinstance(rec, dict):
                    continue
                row = _opp_record_to_row(oid, rec)
                emb_literal = emb_map.get(oid)
                conn.execute(
                    """
                    INSERT INTO opportunities (
                        id, canonical_url, url, title, org, deadline_raw, deadline, status, review_state,
                        vertical, track, track_fit, location, undergrad, fresh_grad, requires_company,
                        is_online, is_free, governorate, source_tier, flag_track,
                        eligibility_level, eligibility_notes, team_requirement, stage_requirement,
                        benefits, why_it_fits, brief, extra, sources, attribution,
                        fit_score_owner, owner_fit_bucket, owner_blocker_tag,
                        first_seen, last_seen, missed_runs, closed_on, previous_deadline,
                        embedding, updated_at
                    ) VALUES (
                        %(id)s, %(canonical_url)s, %(url)s, %(title)s, %(org)s, %(deadline_raw)s, %(deadline)s, %(status)s, %(review_state)s,
                        %(vertical)s, %(track)s, %(track_fit)s, %(location)s, %(undergrad)s, %(fresh_grad)s, %(requires_company)s,
                        %(is_online)s, %(is_free)s, %(governorate)s, %(source_tier)s, %(flag_track)s,
                        %(eligibility_level)s, %(eligibility_notes)s, %(team_requirement)s, %(stage_requirement)s,
                        %(benefits)s, %(why_it_fits)s, %(brief)s::jsonb, %(extra)s::jsonb, %(sources)s, %(attribution)s::jsonb,
                        %(fit_score_owner)s, %(owner_fit_bucket)s, %(owner_blocker_tag)s,
                        %(first_seen)s, %(last_seen)s, %(missed_runs)s, %(closed_on)s, %(previous_deadline)s,
                        %(embedding)s::vector, now()
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        canonical_url = EXCLUDED.canonical_url,
                        url = EXCLUDED.url,
                        title = EXCLUDED.title,
                        org = EXCLUDED.org,
                        deadline_raw = EXCLUDED.deadline_raw,
                        deadline = EXCLUDED.deadline,
                        status = EXCLUDED.status,
                        review_state = EXCLUDED.review_state,
                        vertical = EXCLUDED.vertical,
                        track = EXCLUDED.track,
                        track_fit = EXCLUDED.track_fit,
                        location = EXCLUDED.location,
                        undergrad = EXCLUDED.undergrad,
                        fresh_grad = EXCLUDED.fresh_grad,
                        requires_company = EXCLUDED.requires_company,
                        is_online = EXCLUDED.is_online,
                        is_free = EXCLUDED.is_free,
                        governorate = EXCLUDED.governorate,
                        source_tier = EXCLUDED.source_tier,
                        flag_track = EXCLUDED.flag_track,
                        eligibility_level = EXCLUDED.eligibility_level,
                        eligibility_notes = EXCLUDED.eligibility_notes,
                        team_requirement = EXCLUDED.team_requirement,
                        stage_requirement = EXCLUDED.stage_requirement,
                        benefits = EXCLUDED.benefits,
                        why_it_fits = EXCLUDED.why_it_fits,
                        brief = EXCLUDED.brief,
                        extra = EXCLUDED.extra,
                        sources = EXCLUDED.sources,
                        attribution = EXCLUDED.attribution,
                        fit_score_owner = EXCLUDED.fit_score_owner,
                        owner_fit_bucket = EXCLUDED.owner_fit_bucket,
                        owner_blocker_tag = EXCLUDED.owner_blocker_tag,
                        first_seen = EXCLUDED.first_seen,
                        last_seen = EXCLUDED.last_seen,
                        missed_runs = EXCLUDED.missed_runs,
                        closed_on = EXCLUDED.closed_on,
                        previous_deadline = EXCLUDED.previous_deadline,
                        embedding = COALESCE(EXCLUDED.embedding, opportunities.embedding),
                        updated_at = now()
                    """,
                    {
                        **row,
                        "brief": json.dumps(row["brief"], ensure_ascii=False),
                        "extra": json.dumps(row["extra"], ensure_ascii=False),
                        "attribution": json.dumps(row["attribution"], ensure_ascii=False) if row["attribution"] is not None else None,
                        "embedding": emb_literal,
                    },
                )

                if "user_status" in rec or "user_notes" in rec:
                    ust = rec.get("user_status", "none")
                    if ust not in VALID_USER_STATUSES:
                        ust = "none"
                    unt = str(rec.get("user_notes", "") or "")
                    u_upd = _parse_ts(rec.get("user_updated_at"))
                    if u_upd is not None:
                        conn.execute(
                            """
                            INSERT INTO user_opportunity_state (user_id, opp_id, status, notes, updated_at)
                            VALUES (%s, %s, %s, %s, %s)
                            ON CONFLICT (user_id, opp_id) DO UPDATE SET
                                status = EXCLUDED.status,
                                notes = EXCLUDED.notes,
                                updated_at = EXCLUDED.updated_at
                            WHERE EXCLUDED.updated_at >= user_opportunity_state.updated_at
                            """,
                            (owner_id, oid, ust, unt, u_upd),
                        )
                    else:
                        conn.execute(
                            """
                            INSERT INTO user_opportunity_state (user_id, opp_id, status, notes)
                            VALUES (%s, %s, %s, %s)
                            ON CONFLICT (user_id, opp_id) DO NOTHING
                            """,
                            (owner_id, oid, ust, unt),
                        )

                if row["status"] == "rejected":
                    reason = str(row["extra"].get("rejection_reason") or "استُبعد سابقاً في فحص الشروط")
                    rej_on = _parse_iso_date(row["extra"].get("rejected_on")) or row["last_seen"]
                    recheck = _parse_iso_date(row["extra"].get("recheck_after"))
                    conn.execute(
                        """
                        INSERT INTO rejections (opp_id, scope, reason, rejected_on, recheck_after)
                        VALUES (%s, 'pipeline', %s, %s, %s)
                        ON CONFLICT (opp_id, scope) DO UPDATE SET
                            reason = EXCLUDED.reason,
                            rejected_on = EXCLUDED.rejected_on,
                            recheck_after = EXCLUDED.recheck_after
                        """,
                        (oid, reason, rej_on, recheck),
                    )
            conn.commit()
        self.export_history_json()

    def set_user_state(
        self,
        opp_id: str,
        status: str | None = None,
        note: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any] | None:
        now_dt = datetime.now(CAIRO_TZ)
        is_owner = True
        with self._connect() as conn:
            owner_id = self._ensure_owner_id(conn)
            uid = user_id or owner_id
            is_owner = str(uid) == str(owner_id)
            exists = conn.execute("SELECT id FROM opportunities WHERE id = %s", (opp_id,)).fetchone()
            if not exists:
                return None
            cur = conn.execute(
                "SELECT status, notes FROM user_opportunity_state WHERE user_id = %s AND opp_id = %s",
                (uid, opp_id),
            ).fetchone()
            new_status = status if (status is not None and status in VALID_USER_STATUSES) else (cur["status"] if cur else "none")
            new_note = str(note)[:1000] if note is not None else (cur["notes"] if cur else "")
            conn.execute(
                """
                INSERT INTO user_opportunity_state (user_id, opp_id, status, notes, updated_at)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (user_id, opp_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    notes = EXCLUDED.notes,
                    updated_at = EXCLUDED.updated_at
                """,
                (uid, opp_id, new_status, new_note, now_dt),
            )
            if is_owner:
                conn.execute(
                    """
                    UPDATE opportunities
                    SET extra = COALESCE(extra, '{}'::jsonb) || '{"_has_user_updated_at": true}'::jsonb
                    WHERE id = %s
                    """,
                    (opp_id,),
                )
            conn.commit()
        if is_owner:
            self.export_history_json()
        return {
            "id": opp_id,
            "status": new_status,
            "note": new_note,
            "saved_at": now_dt.isoformat(),
        }

    def bulk_sync_user_state(
        self,
        statuses: dict[str, str],
        notes: dict[str, str],
        user_id: str | None = None,
    ) -> int:
        now_dt = datetime.now(CAIRO_TZ)
        updated = 0
        is_owner = True
        with self._connect() as conn:
            owner_id = self._ensure_owner_id(conn)
            uid = user_id or owner_id
            is_owner = str(uid) == str(owner_id)
            all_ids = set(statuses.keys()) | set(notes.keys())
            if not all_ids:
                return 0
            valid_rows = conn.execute("SELECT id FROM opportunities WHERE id = ANY(%s)", (list(all_ids),)).fetchall()
            valid_ids = {r["id"] for r in valid_rows}
            for oid in valid_ids:
                cur = conn.execute(
                    "SELECT status, notes FROM user_opportunity_state WHERE user_id = %s AND opp_id = %s",
                    (uid, oid),
                ).fetchone()
                st = statuses.get(oid)
                nt = notes.get(oid)
                new_st = st if st in VALID_USER_STATUSES else (cur["status"] if cur else "none")
                new_nt = str(nt)[:1000] if isinstance(nt, str) else (cur["notes"] if cur else "")
                conn.execute(
                    """
                    INSERT INTO user_opportunity_state (user_id, opp_id, status, notes, updated_at)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (user_id, opp_id) DO UPDATE SET
                        status = EXCLUDED.status,
                        notes = EXCLUDED.notes,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (uid, oid, new_st, new_nt, now_dt),
                )
                updated += 1
            if valid_ids and is_owner:
                conn.execute(
                    """
                    UPDATE opportunities
                    SET extra = COALESCE(extra, '{}'::jsonb) || '{"_has_user_updated_at": true}'::jsonb
                    WHERE id = ANY(%s)
                    """,
                    (list(valid_ids),),
                )
            conn.commit()
        if updated > 0 and is_owner:
            self.export_history_json()
        return updated

    def get_user_state_map(self, user_id: str | None = None) -> tuple[dict[str, str], dict[str, str]]:
        with self._connect() as conn:
            uid = user_id or self._ensure_owner_id(conn)
            rows = conn.execute(
                "SELECT opp_id, status, notes FROM user_opportunity_state WHERE user_id = %s",
                (uid,),
            ).fetchall()
        statuses: dict[str, str] = {}
        notes: dict[str, str] = {}
        for r in rows:
            if r["status"] in {"saved", "applied", "dismissed"}:
                statuses[r["opp_id"]] = r["status"]
            if str(r["notes"] or "").strip():
                notes[r["opp_id"]] = str(r["notes"]).strip()
        return statuses, notes

    def reminder_sent(self, opp_id: str, deadline: str, days_before: int, user_id: str | None = None) -> bool:
        dl = _parse_iso_date(deadline)
        if dl is None:
            return False
        with self._connect() as conn:
            uid = user_id or self._ensure_owner_id(conn)
            row = conn.execute(
                "SELECT 1 FROM reminders_sent WHERE user_id = %s AND opp_id = %s AND deadline = %s AND days_before = %s",
                (uid, opp_id, dl, days_before),
            ).fetchone()
            return row is not None

    def mark_reminder(self, opp_id: str, deadline: str, days_before: int, user_id: str | None = None) -> None:
        dl = _parse_iso_date(deadline)
        if dl is None:
            return
        with self._connect() as conn:
            uid = user_id or self._ensure_owner_id(conn)
            conn.execute(
                """
                INSERT INTO reminders_sent (user_id, opp_id, deadline, days_before)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id, opp_id, deadline, days_before) DO NOTHING
                """,
                (uid, opp_id, dl, days_before),
            )
            conn.commit()

    def delete_opportunity(self, opp_id: str) -> bool:
        with self._connect() as conn:
            res = conn.execute("DELETE FROM opportunities WHERE id = %s", (opp_id,))
            conn.commit()
            deleted = res.rowcount > 0
        if deleted:
            self.export_history_json()
        return deleted

    def sync_from_json(self) -> int:
        """Reconcile offline edits in history.json into Postgres using Last-Writer-Wins on user_updated_at."""
        if not self.history_path.exists():
            return 0
        try:
            data = json.loads(self.history_path.read_text(encoding="utf-8"))
        except Exception:
            return 0
        opps = data.get("opportunities", {}) if isinstance(data, dict) else {}
        if not opps:
            return 0

        reconciled = 0
        with self._connect() as conn:
            owner_id = self._ensure_owner_id(conn)
            existing_rows = conn.execute("SELECT id FROM opportunities").fetchall()
            db_opp_ids = {r["id"] for r in existing_rows}

            cur_states = {
                r["opp_id"]: r
                for r in conn.execute(
                    "SELECT opp_id, status, notes, updated_at FROM user_opportunity_state WHERE user_id = %s",
                    (owner_id,),
                ).fetchall()
            }

            for oid, rec in opps.items():
                if oid not in db_opp_ids or not isinstance(rec, dict):
                    continue
                j_st = rec.get("user_status", "none")
                if j_st not in VALID_USER_STATUSES:
                    j_st = "none"
                j_nt = str(rec.get("user_notes", "") or "")
                j_ts = _parse_ts(rec.get("user_updated_at"))
                if j_ts is None:
                    continue
                cur = cur_states.get(oid)
                db_ts = _parse_ts(cur["updated_at"]) if cur else None
                if cur is None or db_ts is None or j_ts > db_ts:
                    if cur is None or cur["status"] != j_st or cur["notes"] != j_nt:
                        conn.execute(
                            """
                            INSERT INTO user_opportunity_state (user_id, opp_id, status, notes, updated_at)
                            VALUES (%s, %s, %s, %s, %s)
                            ON CONFLICT (user_id, opp_id) DO UPDATE SET
                                status = EXCLUDED.status,
                                notes = EXCLUDED.notes,
                                updated_at = EXCLUDED.updated_at
                            """,
                            (owner_id, oid, j_st, j_nt, j_ts),
                        )
                        conn.execute(
                            """
                            UPDATE opportunities
                            SET extra = COALESCE(extra, '{}'::jsonb) || '{"_has_user_updated_at": true}'::jsonb
                            WHERE id = %s
                            """,
                            (oid,),
                        )
                        reconciled += 1
            conn.commit()
        if reconciled > 0:
            self.export_history_json()
        return reconciled

    def record_run(
        self,
        started_at: datetime,
        finished_at: datetime,
        stats: dict[str, Any],
        source_health: list[dict[str, Any]],
    ) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO runs (started_at, finished_at, stats) VALUES (%s, %s, %s::jsonb) RETURNING id",
                (started_at, finished_at, json.dumps(stats, ensure_ascii=False)),
            ).fetchone()
            run_id = int(row["id"])
            for sh in source_health or []:
                conn.execute(
                    """
                    INSERT INTO source_health (run_id, name, url, status, renderer, raw_count, fresh_count, error)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        run_id,
                        str(sh.get("name") or ""),
                        str(sh.get("url") or ""),
                        str(sh.get("status") or ""),
                        str(sh.get("renderer") or "http"),
                        int(sh.get("raw_count") or 0),
                        int(sh.get("fresh_count") or 0),
                        sh.get("error"),
                    ),
                )
            conn.commit()
            return run_id

    def get_approved_scout_candidates(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scout_submissions WHERE status = 'approved' ORDER BY created_at ASC"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            urls = list(r.get("urls") or [])
            raw_txt = str(r.get("raw_text") or "").strip()
            first_line = raw_txt.splitlines()[0][:140] if raw_txt else f"Scout Submission #{r['id']}"
            out.append({
                "scout_id": int(r["id"]),
                "source": f"Scout ({r.get('attribution') or 'Telegram Forward'})",
                "track_hint": "scout",
                "vertical": "tech",
                "worker": "egypt_events",
                "title": first_line,
                "url": urls[0] if urls else "",
                "published_cairo": r["created_at"].date().isoformat() if r.get("created_at") else "",
                "matched_keywords": ["scout"],
                "snippet": raw_txt[:340],
                "attribution": {
                    "type": "scout_forward",
                    "label": r.get("attribution") or "",
                    "origin_chat_title": r.get("origin_chat_title") or "",
                    "origin_chat_username": r.get("origin_chat_username") or "",
                    "tg_username": r.get("tg_username") or "",
                    "scout_submission_id": int(r["id"]),
                },
            })
        return out

    def mark_scout_merged(self, scout_ids: list[int], opp_id: str | None = None) -> None:
        if not scout_ids:
            return
        with self._connect() as conn:
            conn.execute(
                "UPDATE scout_submissions SET status = 'merged', opp_id = COALESCE(%s, opp_id) WHERE id = ANY(%s)",
                (opp_id, scout_ids),
            )
            conn.commit()


def get_store(prefer_pg: bool = True) -> Store:
    load_env_files()
    mode = os.environ.get("RADAR_STORAGE", "auto").strip().lower()
    if mode == "json" or not prefer_pg:
        return JsonStore()

    dsn = os.environ.get("RADAR_DATABASE_URL", "").strip()
    if not dsn:
        if mode == "pg":
            warnings.warn("RADAR_STORAGE=pg set but RADAR_DATABASE_URL is missing; falling back to JsonStore.", stacklevel=2)
        return JsonStore()

    try:
        import psycopg  # type: ignore
    except ImportError:
        if mode == "pg":
            warnings.warn("RADAR_STORAGE=pg set but psycopg is not installed in this interpreter; falling back to JsonStore.", stacklevel=2)
        return JsonStore()

    try:
        with psycopg.connect(dsn, connect_timeout=2) as conn:
            conn.execute("SELECT 1").fetchone()
        return PgStore(dsn=dsn)
    except Exception as exc:
        print(f"[warn] Postgres unreachable ({exc}); falling back to JsonStore.", file=sys.stderr)
        return JsonStore()
