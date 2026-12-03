"""Recoge exportaciones nuevas de producción según reglas persistentes por cuenta.

La vista previa no llama a proveedores. Al aplicar, YouTube se encola y las
rutas delegadas envían o consultan en Buffer según su estado. No lee decisiones de destino del texto generado.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
from typing import Literal

from . import buffer_route

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ..diskutil import sha256_file
from ..errors import ViralgenError
from botocore.exceptions import BotoCoreError, ClientError
from http.client import HTTPException
import sqlite3
from ..render.storage import RenderStorage
from ..schemas.common import Platform
from ..storage import ProcessLock, Storage, iso
from .accounts import load_accounts, resolve_account
from .admission import check_publication_admission, require_mode
from .authorize import build_authorization, store_authorization
from .plan import DestinationRequest, build_publication_plan, normalize_plan, refresh_plan, write_plan
from .queue import enqueue_plan, publication_id_for
from .schemas import AudienceDecision, PublishMode, SyntheticDisclosure, Visibility
from .storage import PublishStorage


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    profile: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    platform: Platform
    alias: str = Field(min_length=1)
    account_id: str = Field(min_length=1)
    visibility: Visibility
    audience: AudienceDecision
    disclosure: SyntheticDisclosure
    since: AwareDatetime | None = None
    transport: Literal['native','buffer'] = 'native'
    buffer_channel: str | None = None
    handle: str | None = None

    @model_validator(mode="after")
    def constraints(self):
        if self.transport == "buffer":
            if (self.platform not in (Platform.INSTAGRAM_REELS, Platform.TIKTOK)
                or self.channel != "curiosidades" or self.visibility is not Visibility.PUBLIC
                or self.audience is not AudienceDecision.NOT_MADE_FOR_KIDS
                or self.disclosure is not SyntheticDisclosure.CONTAINS_REALISTIC_SYNTHETIC_MEDIA
                or not self.buffer_channel or not self.handle):
                raise ValueError("Buffer exige cuenta, canal, perfil de curiosidades y divulgacion de IA")
        elif self.platform is Platform.TIKTOK:
            raise ValueError("TikTok manual no es un transporte automatico")
        if self.platform is Platform.INSTAGRAM_REELS and self.visibility is not Visibility.PUBLIC:
            raise ValueError("Reels requiere una ruta publica explicita")
        if self.audience is AudienceDecision.UNDECIDED or self.disclosure is SyntheticDisclosure.NOT_REVIEWED:
            raise ValueError("La regla necesita decisiones concretas de audiencia y divulgacion")
        return self


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_jobs_since: AwareDatetime
    routes: list[Rule] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_routes(self):
        ids = [(r.profile, r.channel, r.platform, r.account_id) for r in self.routes]
        if len(ids) != len(set(ids)):
            raise ValueError("Ruta duplicada")
        return self


def paths(base, row):
    folder = (base / "jobs" / str(UUID(row["job_id"]))).resolve()
    if not folder.is_relative_to(base.resolve()):
        raise ValueError("Trabajo fuera del directorio de datos")
    def inside(p):
        p = p.resolve(strict=True)
        if not p.is_relative_to(folder):
            raise ValueError("Archivo fuera del trabajo")
        return p
    manifest = inside(folder / "render" / str(UUID(row["render_run_id"])) / "render.json")
    if sha256_file(manifest) != row["manifest_hash"]:
        raise ValueError("El render no coincide con la exportacion")
    scripts = [folder / "script.json", *sorted(folder.glob("script.revision-*.json"))]
    script = next((inside(p) for p in scripts if p.is_file() and sha256_file(inside(p)) == row["script_sha256"]), None)
    if script is None:
        raise ValueError("Falta el guion exacto del render")
    return dict(script_path=script, manifest_path=manifest,
                voice_path=inside(folder / "voice" / str(UUID(row["voice_run_id"])) / "voice.json"),
                media_path=inside(folder / "media" / str(UUID(row["media_run_id"])) / "media.json"))


NUBARIA_MUSIC_SHA = "77a72e074ca326a9d5cfe6a9eff3533624ee276e947dff6897c49af24b77cf6d"


def check_nubaria_sound(rule, manifest):
    if (rule.profile, rule.platform.value, rule.visibility.value) != ("infantil_cuentos", "youtube_shorts", "public"):
        return
    if manifest is None:
        raise ValueError("Falta el manifiesto del montaje público.")
    cues = json.loads(manifest.read_bytes())["audio"]["cues_used"]
    if [(c.get("cue_type"), c.get("sha256")) for c in cues] != [("music", NUBARIA_MUSIC_SHA)]:
        raise ValueError("El montaje público de Nubaria requiere la pista documentada Pasitos en el musgo.")


def prepare(row, rule, base, accounts, settings, now):
    account = resolve_account(accounts, rule.alias, platform=rule.platform)
    if account.account_id != rule.account_id:
        raise ValueError("El ID de la politica no coincide con el catalogo")
    inputs = paths(base, row)
    report = check_publication_admission(**inputs, settings=settings, targets=[rule.platform])
    require_mode(report, PublishMode.REAL)
    check_nubaria_sound(rule, inputs.get('manifest_path'))
    s = report.sources
    if s is None or (s.job_id, s.render_run_id, s.profile_id, s.channel) != (
        row["job_id"], row["render_run_id"], rule.profile, rule.channel
    ):
        raise ValueError("Identidad editorial o render distintos a la ruta")
    identity = f"{s.job_id}|{rule.platform.value}|{rule.account_id}"
    key = "auto-" + hashlib.sha256(identity.encode()).hexdigest()[:32]
    req = DestinationRequest("auto", rule.platform, rule.alias,
                             now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                             "UTC", rule.visibility, notify_subscribers=False, share_to_feed=False)
    plan = build_publication_plan(admission=report, script_path=inputs["script_path"],
                                  requests=[req], accounts=accounts, mode=PublishMode.REAL,
                                  publish_key=key, settings=settings)
    dest = plan.destinations[0]
    if dest.metadata.audience not in (rule.audience, AudienceDecision.UNDECIDED):
        raise ValueError("Audiencia del guion incompatible con la ruta")
    dest.metadata.audience = rule.audience
    dest.metadata.synthetic_disclosure = rule.disclosure
    plan, _ = normalize_plan(refresh_plan(plan, report))
    if plan.destinations[0].pending_requirements:
        raise ValueError(", ".join(r.code for r in plan.destinations[0].pending_requirements))
    return plan


def collect(settings, policy: Policy, apply: bool):
    base = Path(settings.data_dir).resolve()
    actor = "politica:" + hashlib.sha256(policy.model_dump_json().encode()).hexdigest()[:24]
    results = []
    accounts = load_accounts(settings)
    with ProcessLock(base / "publish.lock"), Storage(base) as db:
        store = PublishStorage(db)
        store.migrate()
        RenderStorage(db).migrate()
        db.connect().execute(buffer_route.TABLE)
        if apply:
            for prev in db.connect().execute("SELECT * FROM buffer_outbox WHERE state='waiting_remote'").fetchall():
                try:
                    state = buffer_route.poll(db, prev)
                except (ValueError, OSError, HTTPException, TypeError, KeyError):
                    state = "poll_unavailable"
                results.append(dict(job_id=prev["job"], platform=prev["platform"], state=state))
        for rule in policy.routes:
            rows = db.connect().execute("""
                SELECT r.*, e.sha256 AS manifest_hash FROM render_runs r
                JOIN render_exports e USING(render_run_id,job_id) JOIN jobs j USING(job_id)
                WHERE r.status='completed' AND r.render_status='ready' AND e.status='ready'
                AND r.render_mode='production' AND r.simulation=0 AND j.simulation=0
                AND j.profile_id=? AND j.channel=? AND j.created_at>=?
                AND NOT EXISTS (SELECT 1 FROM publication_jobs pj JOIN publication_destinations pd
                  USING(publication_id) WHERE pj.job_id=j.job_id AND pj.identity_space='real'
                  AND pd.platform=? AND pd.expected_account_id=?)
                AND NOT EXISTS (SELECT 1 FROM buffer_outbox b WHERE b.job=j.job_id AND b.platform=? AND b.account=?)
                ORDER BY j.created_at,r.created_at""",
                (rule.profile, rule.channel, iso(max(policy.new_jobs_since, rule.since or policy.new_jobs_since)), rule.platform.value, rule.account_id, rule.platform.value, rule.account_id)).fetchall()
            counts = {}
            for row in rows:
                counts[row["job_id"]] = counts.get(row["job_id"], 0) + 1
            for row in rows:
                out = dict(job_id=row["job_id"], platform=rule.platform.value)
                try:
                    if counts[row["job_id"]] != 1:
                        raise ValueError("Hay varios montajes finales para el mismo trabajo")
                    if rule.transport == "buffer":
                        video = buffer_route.admit(row, rule, paths(base, row), settings)
                        out["state"] = (buffer_route.deliver(db, store, row, rule, video, actor, settings)
                                        if apply else "eligible_local")
                        results.append(out)
                        continue
                    plan = prepare(row, rule, base, accounts, settings, datetime.now(timezone.utc))
                    out["publish_key"] = plan.publish_key
                    if apply:
                        pid = publication_id_for(plan.publish_key, mode=plan.mode)
                        # No renovar una autorizacion revocada ni repetir una entrega ambigua.
                        if db.connect().execute("SELECT 1 FROM publication_authorizations WHERE publication_id=?",
                                                (pid,)).fetchone():
                            raise ValueError("Hay una autorizacion anterior sin destino: reconciliacion")
                        file = base / "publicaciones" / plan.publish_key / "publication_plan.json"
                        digest = write_plan(file, plan)
                        auth = build_authorization(plan, plan_sha256=digest, operator_identity=actor)
                        store_authorization(store, publication_id=pid, registro=auth)
                        enqueue_plan(store, plan=plan, plan_sha256=digest, publication_id=pid, settings=settings)
                    out["state"] = "scheduled_local" if apply else "eligible"
                except (ValueError, OSError, ViralgenError) as exc:
                    out.update(state="blocked", reason=str(exc)[:500])
                except (BotoCoreError, ClientError, HTTPException, sqlite3.IntegrityError, KeyError, TypeError) as exc:
                    out.update(state="blocked", reason=type(exc).__name__)
                results.append(out)
    return dict(command="publish collect", apply=apply, actor=actor, results=results)
