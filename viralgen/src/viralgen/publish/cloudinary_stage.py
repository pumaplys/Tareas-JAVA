"""Vídeo original en Cloudinary: subida firmada y comprobación pública del MP4."""
import hashlib
import os
import re
import time
from pathlib import Path

import httpx2

from ..diskutil import sha256_file

MAX_BYTES = 100_000_000  # límite local de esta integración
NAMES = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")


def credentials():
    cloud, key, secret = (os.environ.get(name, "") for name in NAMES)
    if not (re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", cloud)
            and re.fullmatch(r"[0-9]{5,64}", key)
            and re.fullmatch(r"[A-Za-z0-9_-]{8,256}", secret)):
        raise ValueError("Revisa Cloud name, API key y API secret de Cloudinary.")
    return cloud, key, secret


def signed(params, key, secret):
    # Estos campos son controlados por el adaptador, nunca por el guion.
    fields = dict(params, timestamp=str(int(time.time())))
    canonical = "&".join(f"{k}={fields[k]}" for k in sorted(fields))
    return dict(fields, api_key=key,
                signature=hashlib.sha256((canonical + secret).encode()).hexdigest())


def check(response, action):
    if response.status_code != 200:
        raise ValueError(f"Cloudinary {action}: HTTP {response.status_code}.")
    return response.json()


def upload(client, path, digest, public_id):
    cloud, key, secret = credentials()
    size = path.stat().st_size
    if not (0 < size <= MAX_BYTES and re.fullmatch("[0-9a-f]{64}", digest)
            and sha256_file(path) == digest):
        raise ValueError("El MP4 cambió, está vacío o supera los 100 MB.")
    with path.open("rb") as f:
        resp = client.post(f"https://api.cloudinary.com/v1_1/{cloud}/video/upload",
                           data=signed(dict(public_id=public_id, overwrite="false"), key, secret),
                           files={"file": ("video.mp4", f, "video/mp4")})
    data = check(resp, "subida")
    version = str(data.get("version", ""))
    url = f"https://res.cloudinary.com/{cloud}/video/upload/v{version}/{public_id}.mp4"
    if not (re.fullmatch("[1-9][0-9]*", version) and data.get("public_id") == public_id
            and data.get("secure_url") == url):
        raise ValueError("Cloudinary no confirmó la identidad y URL del vídeo.")
    # Sólo esta URL canónica; GET anónimo, sin secretos, límites de memoria y tamaño.
    sha, count = hashlib.sha256(), 0
    with client.stream("GET", url) as r:
        if r.status_code != 200 or r.headers.get("content-type","").split(";")[0].lower() != "video/mp4":
            raise ValueError(f"El enlace no sirve un MP4 público (HTTP {r.status_code}).")
        for chunk in r.iter_bytes(65536):
            count += len(chunk)
            if count > size:
                raise ValueError("El vídeo servido excede el original.")
            sha.update(chunk)
    if count != size or sha.hexdigest() != digest:
        raise ValueError("El MP4 descargado no coincide con el aprobado.")
    return url


def client():
    return httpx2.Client(timeout=120, follow_redirects=False, trust_env=False,
                         transport=httpx2.HTTPTransport(retries=0))


def stage(path: Path, digest: str):
    try:
        with client() as c:
            return upload(c, path, digest, "viralgen-rarezas/" + digest)
    except httpx2.HTTPError:
        raise ValueError("Transporte Cloudinary interrumpido; no se envió el post a Buffer.") from None


def remove_probe(c, public_id):
    if not re.fullmatch(r"viralgen-diagnostico/[a-f0-9]{32}", public_id):
        raise ValueError("Solo se pueden borrar los clips de diagnóstico.")
    cloud, key, secret = credentials()
    data = check(c.post(f"https://api.cloudinary.com/v1_1/{cloud}/video/destroy",
                        data=signed(dict(public_id=public_id,invalidate="true"),key,secret)), "borrado")
    if data.get("result") != "ok":
        raise ValueError("Cloudinary no confirmó el borrado del clip de prueba.")
