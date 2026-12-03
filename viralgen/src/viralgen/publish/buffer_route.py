"""Publicación delegada en Buffer. Nunca reenvía createPost si perdió la respuesta."""
import hashlib
import http.client
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit

from ..diskutil import sha256_file
from ..schemas.document import ScriptDocument
from ..render.admission import check_render_admission, resolve_inside
from ..render.schemas import RenderManifest

TABLE = """CREATE TABLE IF NOT EXISTS buffer_outbox (
    job TEXT NOT NULL, platform TEXT NOT NULL, account TEXT NOT NULL, channel TEXT NOT NULL,
    video TEXT NOT NULL, intent TEXT NOT NULL, state TEXT NOT NULL,
    provider_id TEXT, link TEXT, created_at TEXT NOT NULL, polls INTEGER NOT NULL DEFAULT 0,
    UNIQUE(job,platform,account), UNIQUE(video,platform,account))"""

CHANNELS = """query Channels($input: ChannelsInput!){channels(input:$input){
id service serviceId name type isDisconnected isLocked isQueuePaused}}"""
CREATE = """mutation Create($input:CreatePostInput!){createPost(input:$input){
__typename ... on PostActionSuccess{post{id channelId}} ... on MutationError{message}}}"""
POST = """query Check($input:PostInput!){post(input:$input){
id channelId status schedulingType externalLink}}"""


class BufferError(ValueError):
    pass


def gql(query, variables):
    token = os.environ.get("BUFFER_API_KEY")
    if not token:
        raise BufferError("Falta BUFFER_API_KEY")
    conn = http.client.HTTPSConnection("api.buffer.com", timeout=30)
    try:
        conn.request("POST", "/", json.dumps(dict(query=query, variables=variables)), {
            "Authorization": "Bearer " + token, "Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise BufferError(f"Buffer HTTP {resp.status}")
        body = json.loads(resp.read(2**20))
        if body.get("errors") or not isinstance(body.get("data"), dict):
            raise BufferError("Error GraphQL; revisar permisos o contrato")
        return body["data"]
    finally:
        conn.close()


def channels():
    org = os.environ.get("BUFFER_ORGANIZATION_ID")
    if not org:
        raise BufferError("Falta BUFFER_ORGANIZATION_ID")
    return gql(CHANNELS, {"input": {"organizationId": org}})["channels"]


def check_channel(rule, found):
    service = {"instagram_reels":"instagram", "tiktok":"tiktok"}[rule.platform.value]
    channel = next((c for c in found if c["id"] == rule.buffer_channel), None)
    if not channel or (channel["service"], channel["serviceId"]) != (service, rule.account_id):
        raise BufferError("Canal/red/cuenta de Buffer no coincide con la regla")
    if channel["name"].lower().lstrip("@") != rule.handle.lower().lstrip("@"):
        raise BufferError("El nombre de usuario de la cuenta no coincide")
    if any(channel[k] is not False for k in ("isDisconnected", "isLocked", "isQueuePaused")):
        raise BufferError("Canal desconectado, bloqueado o pausado")
    if service == "instagram" and channel["type"] == "profile":
        raise BufferError("Instagram personal solo admite notificaciones")


def staging_backend():
    backend = os.environ.get("VIRALGEN_BUFFER_HOSTING", "s3")
    if backend == "cloudinary":
        from .cloudinary_stage import credentials
        credentials()
    elif backend != "s3" or not all(os.getenv(k) for k in ("VIRALGEN_BUFFER_BUCKET", "AWS_REGION")):
        raise BufferError("Falta configurar el alojamiento de los vídeos de Buffer.")
    return backend


def stage(path, digest):
    if staging_backend() == "cloudinary":
        from .cloudinary_stage import stage as cloudinary_stage
        return cloudinary_stage(path, digest)
    import boto3
    from botocore.config import Config
    from boto3.s3.transfer import TransferConfig
    bucket, region = (os.environ.get(k) for k in ("VIRALGEN_BUFFER_BUCKET","AWS_REGION"))
    if not bucket or not region:
        raise BufferError("Falta el bucket AWS S3 privado o AWS_REGION")
    if sha256_file(path) != digest:
        raise BufferError("Cambio el MP4 admitido")
    session = boto3.Session(region_name=region)
    cred = session.get_credentials()
    if not cred or (hasattr(cred, "refresh_needed") and cred.refresh_needed(7200)):
        raise BufferError("Credenciales de staging sin vigencia suficiente")
    s3 = session.client("s3", config=Config(signature_version="s3v4"))
    key = f"viralgen-buffer/{digest}.mp4"
    with path.open("rb") as f:
        s3.upload_fileobj(f, bucket, key, ExtraArgs={"ContentType": "video/mp4"},
                          Config=TransferConfig(use_threads=False))
    if sha256_file(path) != digest:
        raise BufferError("Archivo modificado durante el staging")
    return s3.generate_presigned_url("get_object", Params={"Bucket":bucket,"Key":key}, ExpiresIn=7200)


@dataclass(frozen=True)
class Video:
    path: Path
    sha: str
    caption: str


def admit(row, rule, paths, settings):
    report = check_render_admission(**paths, settings=settings)
    if not report.contract_valid or not report.admissible_for_publisher:
        raise BufferError("Montaje no admisible: " + "; ".join(report.reasons)[:300])
    manifest = RenderManifest.model_validate_json(paths["manifest_path"].read_bytes())
    script = ScriptDocument.model_validate_json(paths["script_path"].read_bytes())
    if (manifest.job_id, manifest.render_run_id, script.profile_id, script.channel.value) != (
        row["job_id"], row["render_run_id"], rule.profile, rule.channel):
        raise BufferError("El paquete no corresponde a la ruta editorial")
    entry = next((e for e in script.publishing if e.platform == rule.platform), None)
    if not entry or not entry.caption.strip() or (entry.made_for_kids is True or script.channel.value=="infantil"):
        raise BufferError("Esta ruta solo admite Rarezas, con texto propio por red")
    caption = entry.caption + ("\n\n" + " ".join("#"+h for h in entry.hashtags) if entry.hashtags else "")
    if len(caption) > 2200:
        raise BufferError("El texto excede el limite editorial")
    p = resolve_inside(paths["manifest_path"].parent, manifest.output.path)
    if not p or p.stat().st_size > settings.publish_max_video_mib*1024**2:
        raise BufferError("Ruta o tamano de video no admisible")
    return Video(p, manifest.output.sha256, caption)


def deliver(db, store, row, rule, video, actor, settings):
    plat, account, job = rule.platform.value, rule.account_id, row["job_id"]
    check_channel(rule, channels())
    # Conservar la reserva ANTES de stage/create. Incluso tras un apagado,
    # 'submitting' no autoriza una nueva mutacion automatica.
    now = datetime.now(timezone.utc).isoformat()
    today = now[:10]
    limit = settings.publish_max_new_real_per_account_per_day
    with db.write() as con:
        taken = con.execute("SELECT count(*) FROM buffer_outbox WHERE platform=? AND account=? AND substr(created_at,1,10)=?",
                            (plat,account,today)).fetchone()[0]
        if taken >= limit:
            raise BufferError("Tope diario de la cuenta")
        receipt = {"job":job, "platform":plat, "account":account, "channel":rule.buffer_channel,
                   "mp4_sha256":video.sha, "caption":video.caption, "rule":rule.model_dump(mode="json"), "actor":actor}
        con.execute("INSERT INTO buffer_outbox(job,platform,account,channel,video,intent,state,provider_id,link,created_at) VALUES(?,?,?,?,?,?,'submitting',NULL,NULL,?)",
                    (job,plat,account,rule.buffer_channel,video.sha,json.dumps(receipt,ensure_ascii=False),now))
    pid = "buffer-" + hashlib.sha256(f"{job}|{plat}|{account}".encode()).hexdigest()[:24]
    state, provider_id = "needs_review", None
    try:
        store.reserve_delivery(identity_space="real",platform=plat,account_key=account,
                               video_sha256=video.sha,publication_id=pid,destination_id="buffer")
        url = stage(video.path,video.sha)
        service = "instagram" if plat=="instagram_reels" else "tiktok"
        meta = {"isAiGenerated":True}
        if service=="instagram":
            meta.update(type="reel", shouldShareToFeed=False)
        result = gql(CREATE, {"input": {"text":video.caption,"channelId":rule.buffer_channel,
                     "schedulingType":"automatic","mode":"shareNow","assets":[{"video":{"url":url}}],
                     "aiAssisted":True,"needsApproval":False,"metadata":{service:meta}}})["createPost"]
        if result.get("__typename")!="PostActionSuccess":
            raise BufferError("Buffer no confirmo la creacion; no se reenvia")
        post = result["post"]
        if post.get("channelId") != rule.buffer_channel or not post.get("id"):
            raise BufferError("Falta confirmacion de la identidad del post de Buffer")
        state, provider_id = "waiting_remote", post["id"]
    finally:
        with db.write() as con:
            con.execute("UPDATE buffer_outbox SET state=?,provider_id=? WHERE job=? AND platform=? AND account=?",
                        (state,provider_id,job,plat,account))
    return state


def poll(db, row):
    with db.write() as con:
        con.execute("UPDATE buffer_outbox SET polls=polls+1 WHERE job=? AND platform=? AND account=?",
                    (row["job"],row["platform"],row["account"]))
        if row["polls"] >= 12:
            con.execute("UPDATE buffer_outbox SET state='needs_review' WHERE job=? AND platform=? AND account=?",
                        (row["job"],row["platform"],row["account"]))
            return "needs_review"
    post = gql(POST,{"input":{"id":row["provider_id"]}})["post"] or {}
    service = "tiktok" if row["platform"]=="tiktok" else "instagram"
    link = post.get("externalLink") or ""
    u = urlsplit(link)
    if (post.get("id"),post.get("channelId"),post.get("schedulingType")) != (
            row["provider_id"],row["channel"],"automatic"):
        state = "needs_review"
    elif post.get("status")=="sent":
        path_pattern = r"/@[^/]+/video/[0-9]+/?" if service=="tiktok" else r"/(?:p|reel)/[A-Za-z0-9_-]+/?"
        state = "delivered" if (u.scheme=="https" and u.hostname in (service+".com","www."+service+".com")
                                and re.fullmatch(path_pattern,u.path)) else "needs_review"
    elif post.get("status") in ("sending","scheduled"):
        state = "waiting_remote"
    else:
        state = "needs_review"
    with db.write() as con:
        con.execute("UPDATE buffer_outbox SET state=?,link=? WHERE job=? AND platform=? AND account=?",
                    (state,link if state=="delivered" else None,row["job"],row["platform"],row["account"]))
    return state
