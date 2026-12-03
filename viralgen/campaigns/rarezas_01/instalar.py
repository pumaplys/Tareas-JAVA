"""Instala exclusivamente el productor Rarezas. La creación real la hace systemd."""
import array
import fcntl
import grp
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import wave
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from campana import ACCOUNTS, key, rows
from viralgen.evidence import SourcePack, usable_facts
from viralgen.profiles import load_profiles
from viralgen.publish.autocollect import Policy
from viralgen.voice.profiles import load_voice_profiles, SoundAssetsFile

SRC = Path(__file__).resolve().parent
APP = Path("/opt/viralgen-automatico")
CONF = Path("/etc/viralgen")
DST = CONF/"rarezas-v1"
UNIT = "viralgen-produce@rarezas"
PY = "/opt/viralgen-repo/viralgen/.venv/bin/python"
DROP = Path("/etc/systemd/system")/(UNIT+".service.d")/"60-campana.conf"
DROP_TEXT = f"""[Service]
EnvironmentFile=
EnvironmentFile={DST}/produccion.env
ExecStart=
ExecStart=/usr/bin/flock --wait 3600 /var/lib/viralgen/produccion.lock {PY} {DST}/campana.py
"""
NAMES = {"OPENAI_API_KEY","OPENAI_MODEL","OPENAI_IMAGE_MODEL","ELEVENLABS_API_KEY",
         "ELEVENLABS_MODEL_ID","ELEVENLABS_VOICE_ID"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inputs(path):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o600,
            "Se esperaba un archivo privado de root: " + path.name)
    conf = {}
    for line in path.read_text().splitlines():
        k, sep, v = line.partition("=")
        if k in NAMES:
            require(k not in conf and sep and re.fullmatch(r"[a-zA-Z0-9._+/=-]+", v), "Formato inesperado: "+k)
            conf[k] = v
    require(set(conf) == NAMES, "Falta configuración de voz o imágenes")
    return conf


def verify_routes(path):
    policy = Policy.model_validate_json(path.read_bytes())
    routes = [r for r in policy.routes if r.profile == "curiosidades_corto"]
    require(len(routes) == 2 and {r.platform.value: (r.account_id, r.buffer_channel)
            for r in routes} == ACCOUNTS and all(r.transport=="buffer" and r.handle=="rarezasalminuto"
            for r in routes), "Las dos rutas públicas de Rarezas no coinciden")


def musica(path):
    # Instrumental sintetizada desde cero; no usa grabaciones ni melodías importadas.
    sr = 24000
    notes = [62,69,65,72, 60,67,64,71, 58,65,62,69, 60,64,67,69]
    with wave.open(str(path), "wb") as w:
        w.setparams((1,2,sr,0,"NONE","not compressed"))
        for step in range(80):
            f = 440 * 2 ** ((notes[step % len(notes)]-69)/12)
            frames = array.array("h")
            for j in range(sr*3//5):
                t = j/sr
                amp = min(1,t/.025)*max(0,1-t/.6)**2
                frames.append(round(9500*amp*(math.sin(math.tau*f*t)+.18*math.sin(2*math.tau*f*t))))
            if sys.byteorder != "little":
                frames.byteswap()
            w.writeframes(frames.tobytes())


def material(stage):
    catalog = json.loads((stage/"catalogo.json").read_bytes())
    for item in catalog:
        pack = SourcePack.model_validate({"schema_version":"1.0", "pack_id":"rarezas_"+item["id"],
            "description":"Catálogo editorial preparado a partir de NASA Science. No contiene archivos de NASA.",
            "facts":[dict(fact_id=item["id"]+"_"+str(i), claim_text=c, source_url=item["fuente"],
                       source_title=item["titulo"], evidence_excerpt=e, checked_at="2026-12-03T00:00:00Z",
                       review_status="approved", demo_only=False) for i,(c,e) in enumerate(item["hechos"],1)]})
        require(not usable_facts(pack, simulation=False)[1], "Hechos no admitidos")
        (stage/(item["id"]+".json")).write_text(pack.model_dump_json(indent=2))
    track = stage/"pulso.wav"
    musica(track)
    voices = load_voice_profiles().model_copy(deep=True)
    voice, = [v for v in voices.profiles if v.profile_id=="curiosidades_corto"]
    voice.music_asset_id = "pulso_rarezas"
    sounds = SoundAssetsFile.model_validate({"schema_version":"1.0","assets":[{
        "asset_id":voice.music_asset_id,"kind":"music","path":str(DST/track.name),
        "sha256":hashlib.sha256(track.read_bytes()).hexdigest(),
        "license_note":"Composición y síntesis originales para la campaña pública Rarezas, sin muestras externas."}]})
    (stage/"sonidos.json").write_text(sounds.model_dump_json())
    (stage/"voces.json").write_text(voices.model_dump_json())


def main():
    require(os.geteuid()==0, "Ejecuta como root en la VPS.")
    os.umask(0o077)
    os.chdir(APP)
    verify_routes(CONF/"rutas.json")
    require((CONF/"buffer.env").is_file() and (CONF/"buffer.env").stat().st_mode & 0o077 == 0, "Falta buffer.env privado")
    subprocess.run(["systemctl","is-active","--quiet","viralgen-publish-worker.timer"],check=True)
    collector = subprocess.check_output(["systemctl","show","viralgen-publish-worker.service",
                                         "-p","ExecStartPre","--value"],text=True)
    require("publish collect" in collector and "--apply" in collector and str(CONF/"rutas.json") in collector,
            "El trabajador activo no tiene el colector de rutas esperado.")
    profile, = [p for p in load_profiles(APP/"examples/perfiles_solo_imagenes.json").profiles
                if p.profile_id=="curiosidades_corto"]
    require(profile.video_scene_budget==0 and set(profile.target_platforms)==set(ACCOUNTS), "Perfil inesperado")
    require(not DROP.is_symlink() and (not DROP.exists() or DROP.read_text()==DROP_TEXT), "Unidad de Rarezas distinta")
    require(not (CONF/"produccion-rarezas.env").exists() and not (CONF/"campana-rarezas.json").exists(), "Ya existe otra campaña de Rarezas")
    # Se instala la misma versión del productor que se prueba en el checkout.
    srcprod = SRC.parents[1]/"tools/produccion_programada.py"
    if not os.path.lexists(DST):
        require(not DROP.exists(), "Instalación anterior incompleta: falta material")
        require(subprocess.run(["systemctl","is-active","--quiet",UNIT+".service"]).returncode != 0, "Otra producción ya activa")
        require(subprocess.run(["systemctl","is-enabled","--quiet",UNIT+".timer"]).returncode != 0, "Ya existe otro temporizador activo")
        first = datetime.now(ZoneInfo("Europe/Madrid")).date()
        for i in range(3):
            k = key(first+timedelta(days=i*7))
            base = Path("/var/lib/viralgen")
            require(not rows(base, "viralgen.sqlite3", "jobs", "SELECT 1 FROM jobs WHERE job_key=?", (k,)) and
                    not rows(base, "produccion-periodica.sqlite3", "episodios", "SELECT 1 FROM episodios WHERE clave=?", (k,)),
                    "La fecha ya pertenece a otro episodio: "+k)
        values = inputs(CONF/"produccion-nubaria.env")
        values.update(VIRALGEN_VOICE_PROFILES_PATH=str(DST/"voces.json"),VIRALGEN_SOUND_ASSETS_PATH=str(DST/"sonidos.json"),
                      VIRALGEN_VOICE_ENABLE_MUSIC="true",VIRALGEN_VOICE_ENABLE_SFX="false", VIRALGEN_MAX_CALLS_PER_JOB="6",
                      VIRALGEN_MAX_TRANSPORT_RETRIES="0",VIRALGEN_VOICE_MAX_REQUESTS_PER_JOB="8",
                      VIRALGEN_VOICE_MAX_TRANSPORT_RETRIES="0",VIRALGEN_MEDIA_MAX_GENERATION_ATTEMPTS="10",
                      VIRALGEN_MEDIA_MAX_SAFE_RETRIES="0",VIRALGEN_MEDIA_MAX_VIDEO_SCENES="0")
        gid = grp.getgrnam("viralgen").gr_gid
        with tempfile.TemporaryDirectory(dir=CONF) as t:
            stage = Path(t)/"campaign"
            stage.mkdir()
            for name in ("campana.py","catalogo.json"):
                shutil.copyfile(SRC/name,stage/name)
            shutil.copyfile(srcprod,stage/srcprod.name)
            (stage/"inicio").write_text(first.isoformat())
            material(stage)
            secret = stage/"produccion.env"
            secret.write_text("".join(f"{k}={v}\n" for k,v in values.items()))
            secret.chmod(0o600)
            for f in stage.iterdir():
                if f != secret:
                    os.chown(f,0,gid); f.chmod(0o640)
            os.chown(stage,0,gid); stage.chmod(0o750)
            stage.rename(DST)
    for f in (SRC/"campana.py", SRC/"catalogo.json", srcprod):
        require((DST/f.name).read_bytes()==f.read_bytes(),"Instalación distinta; no se sustituye.")
    require(not DST.is_symlink() and (DST/"produccion.env").is_file(), "Configuración incompleta")
    if not DROP.exists():
        DROP.parent.mkdir(mode=0o755,exist_ok=True)
        with DROP.open("x") as f:
            f.write(DROP_TEXT); os.fchmod(f.fileno(),0o644)
    subprocess.run(["systemctl","daemon-reload"],check=True)
    subprocess.run(["runuser","-u","viralgen","--","python3",str(DST/"campana.py"),"--estado"],check=True)
    subprocess.run(["systemctl","enable","--now",UNIT+".timer"],check=True)
    subprocess.run(["systemctl","start","--no-block",UNIT+".service"],check=True)
    print("CAMPANA_RAREZAS_ACTIVA | 3 episodios | consulta los recibos de cada red")


if __name__=="__main__":
    with open("/run/lock/viralgen-instalacion.lock","a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        main()
