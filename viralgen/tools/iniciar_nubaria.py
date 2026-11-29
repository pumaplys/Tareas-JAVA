#!/usr/bin/env python3
"""Alta única del productor de Nubaria en la VPS del piloto. Usar por SSH con TTY."""
import getpass
import grp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

from viralgen.voice.audio import read_wav_info
from viralgen.voice.profiles import SoundAssetsFile, load_voice_profiles

APP = Path("/opt/viralgen-automatico")
CONF = Path("/etc/viralgen")
CHANNEL = "UCv_-kcUqN4wHOnBOzHHkTHA"
TRACK = Path("/root/viralgen-datos/editorial/nubaria-001/mezcla-musical-v1/Nubaria-01-Musica-instrumental.wav")
HASH = "ad69329a05469f16e1c72d268b008b8e363afad8ed2c1d5882fd3ae9d2657fc6"
SERVICE = "viralgen-produce@nubaria.service"
TIMER = "viralgen-produce@nubaria.timer"
POLICY = CONF / "rutas.json"
BRIEF = ("Un cuento original de Lumi con un pequeño misterio cotidiano. Una sola protagonista, "
         "siete escenas solo de imagen, unas 94 a 100 palabras en español. Empieza con una pregunta "
         "concreta, prueba dos pistas y responde a esa misma pregunta en el cierre. No repitas "
         "el puente con hipo, la bellota ni los cuentos previos. Para niños de 5 a 8 años.")


def config(folder, day):
    model = load_voice_profiles().model_copy(deep=True)
    profile, = [v for v in model.profiles if v.profile_id == "infantil_cuentos"]
    profile.music_asset_id = "nubaria_instrumental"
    assets = SoundAssetsFile.model_validate({"schema_version": "1.0", "assets": [{
        "asset_id": profile.music_asset_id, "kind": "music", "sha256": HASH,
        "path": str(folder / "instrumental.wav"), "license_note": "Instrumental aportado para el piloto privado de Nubaria."}]})
    campaign = {"profile": profile.profile_id, "brief": BRIEF, "weekdays": [day], "duration": 50}
    values = {
        "OPENAI_MODEL": "gpt-6.1-terra", "OPENAI_IMAGE_MODEL": "gpt-image-2.6-sunburst",
        "ELEVENLABS_MODEL_ID": "eleven_multilingual_v2", "ELEVENLABS_VOICE_ID": "ByzPpv6d6pT90CCpgb7k",
        "VIRALGEN_VOICE_ENABLE_MUSIC": "true", "VIRALGEN_SOUND_ASSETS_PATH": str(folder / "sonidos.json"),
        "VIRALGEN_VOICE_PROFILES_PATH": str(folder / "voces.json"), "VIRALGEN_MAX_CALLS_PER_JOB": "6",
        "VIRALGEN_MAX_TRANSPORT_RETRIES": "0", "VIRALGEN_VOICE_MAX_REQUESTS_PER_JOB": "10",
        "VIRALGEN_VOICE_MAX_TRANSPORT_RETRIES": "0", "VIRALGEN_MEDIA_MAX_GENERATION_ATTEMPTS": "12",
        "VIRALGEN_MEDIA_MAX_SAFE_RETRIES": "0", "VIRALGEN_MEDIA_MAX_VIDEO_SCENES": "0",
    }
    return campaign, model.model_dump_json(), assets.model_dump_json(), values


def leer_clave(name):
    """Acepta una sola credencial. Los diagnósticos no incluyen su contenido."""
    while True:
        try:
            raw = getpass.getpass(name + " (oculta; pulsa Enter tras pegar): ")
        except (EOFError, KeyboardInterrupt):
            raise SystemExit("\nCancelado. Sin cambios.") from None
        val = raw.strip()
        if val.startswith("\x1b[200~") and val.endswith("\x1b[201~"):
            val = val[6:-6].strip()
        # Permite pegar una asignación o comillas, sin ejecutar ni evaluar el texto.
        val = re.sub(rf"^(?:export[ \t]+)?{re.escape(name)}[ \t]*=[ \t]*", "", val)
        if len(val) >= 2 and (val[0], val[-1]) in {('"','"'), ("'","'"), ("“","”"), ("‘","’")}:
            val = val[1:-1].strip()
        if not val:
            reason = "No se recibió texto. Pega con clic derecho en la terminal."
        elif any(x in val for x in ("...", "…", "*", "•")):
            reason = "Parece una clave enmascarada. Usa el secreto completo guardado."
        elif re.match(r"(?:OPENAI|ELEVENLABS)_API_KEY\s*=", val):
            reason = "La asignación no corresponde a la clave solicitada."
        elif val.startswith("key_"):
            reason = "Parece un ID de seguimiento. Usa el secreto, no el identificador del panel."
        elif not re.fullmatch(r"[A-Za-z0-9._+=/-]+", val):
            reason = "La copia contiene caracteres no admitidos. Copia solo el secreto en una línea."
        elif name == "OPENAI_API_KEY" and not val.startswith("sk-"):
            reason = "Se esperaba el secreto de OpenAI que empieza por sk-, no un nombre o ID."
        else:
            return val
        print(f"{name}: {reason} Vuelve a intentarlo o pulsa Ctrl+C.", file=sys.stderr)


def main():
    if os.geteuid() or not sys.stdin.isatty():
        sys.exit("Requiere SSH interactivo como root.")
    os.umask(0o077)
    os.chdir(APP)
    subprocess.run(["systemctl", "is-active", "--quiet", "viralgen-publish-worker.timer"], check=True)
    if not Path("/etc/systemd/system/viralgen-publish-worker.service.d/60-colector.conf").is_file():
        sys.exit("Falta instalar el colector.")
    policy = json.loads(POLICY.read_bytes())
    routes = [r for r in policy["routes"] if r["profile"] == "infantil_cuentos"]
    if len(routes) != 1 or any(routes[0].get(k) != v for k,v in {
        "platform":"youtube_shorts","alias":"nubaria","account_id":CHANNEL,"visibility":"private",
        "channel":"infantil","audience":"made_for_kids","disclosure":"contains_realistic_synthetic_media"}.items()):
        sys.exit("La ruta de Nubaria no coincide con el piloto privado.")
    folder = CONF / "material-nubaria"
    camp, env = CONF / "campana-nubaria.json", CONF / "produccion-nubaria.env"
    if any(os.path.lexists(p) for p in (folder,camp,env)):
        sys.exit("CONFIGURACION_EXISTENTE. No se sobrescribe ni se inicia otro episodio.")
    if hashlib.sha256(TRACK.read_bytes()).hexdigest() != HASH or read_wav_info(TRACK).duration_s <= 0:
        sys.exit("La pista no coincide con el WAV validado.")
    checked = subprocess.check_output(["systemctl","show",SERVICE,"-p","LoadState","--value"],text=True).strip()
    if checked != "loaded" or subprocess.run(["systemctl","is-enabled","--quiet",TIMER]).returncode == 0:
        sys.exit("Estado inesperado del servicio o temporizador de producción.")
    choice = input("Cadencia: Enter = solo segundo cuento; SEMANAL = ahora y cada semana el mismo día: ").strip()
    if choice not in ("", "SEMANAL"):
        sys.exit("Opcion desconocida. Sin cambios.")
    keys = {name: leer_clave(name) for name in ("OPENAI_API_KEY", "ELEVENLABS_API_KEY")}
    day = datetime.now(ZoneInfo("Europe/Madrid")).isoweekday()
    campaign, voices, sounds, values = config(folder, day)
    gid = grp.getgrnam("viralgen").gr_gid
    with tempfile.TemporaryDirectory(dir=CONF) as t:
        stage = Path(t)
        def put(name, contents, secret=False):
            p = stage/name
            p.write_text(contents,encoding="utf-8")
            os.chown(p,0,0 if secret else gid)
            p.chmod(0o600 if secret else 0o640)
            return p
        (stage/"musica").mkdir()
        material = stage/"musica"
        shutil.copyfile(TRACK, material/"instrumental.wav")
        (material/"voces.json").write_text(voices)
        (material/"sonidos.json").write_text(sounds)
        for item in material.iterdir():
            os.chown(item,0,gid); item.chmod(0o640)
        os.chown(material,0,gid); material.chmod(0o750)
        c = put("campana",json.dumps(campaign,ensure_ascii=False))
        e = put("variables","".join(f"{k}={v}\n" for k,v in (values|keys).items()),True)
        # No sustituir archivos; si la instalacion falla, deshacer solo los propios.
        folder.mkdir()
        try:
            os.chown(folder,0,gid); folder.chmod(0o750)
            for item in material.iterdir(): os.link(item,folder/item.name)
            os.link(c,camp)
            try:
                os.link(e,env)
            except BaseException:
                camp.unlink()
                raise
        except BaseException:
            shutil.rmtree(folder)
            raise
    subprocess.run(["systemctl","start","--no-block",SERVICE], check=True)
    print("SEGUNDO_CUENTO_ENCOLADO: producción solicitada; todavía no acredita entrega.", flush=True)
    if choice:
        subprocess.run(["systemctl","enable","--now",TIMER],check=True)
        print("CAMPANA_SEMANAL_ACTIVA")
    else:
        print("SIN_RECURRENCIA: el temporizador de publicación sigue activo.")


if __name__ == "__main__":
    main()
