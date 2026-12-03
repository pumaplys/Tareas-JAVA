"""Transición local del piloto. Sin --aplicar verifica sin escribir ni publicar."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import tempfile

from pasitos import compose
from viralgen.diskutil import sha256_file
from viralgen.publish.autocollect import Policy, NUBARIA_MUSIC_SHA
from viralgen.voice.profiles import SoundAssetsFile

CONF = Path("/etc/viralgen")
DATA = Path("/var/lib/viralgen")
APP = Path("/opt/viralgen-automatico")
CODE = Path("src/viralgen/publish/autocollect.py")
OLD_CODE = "104aa9276eadbf0562b41d13e7a691e75e53eef29f512c9d05ee2ca4df7c7707"
OLD_MUSIC = "ad69329a05469f16e1c72d268b008b8e363afad8ed2c1d5882fd3ae9d2657fc6"
ID = "UCv_-kcUqN4wHOnBOzHHkTHA"


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def transition(raw, now):
    p = json.loads(raw)
    Policy.model_validate(p)
    rules = [r for r in p["routes"] if r["profile"]=="infantil_cuentos"]
    need(len(rules)==1, "Nubaria no tiene una única ruta")
    r, = rules
    need(all(r.get(k)==v for k,v in dict(platform="youtube_shorts",alias="nubaria",
         channel="infantil",account_id=ID,audience="made_for_kids",
         disclosure="contains_realistic_synthetic_media").items()) and r.get("transport","native")=="native",
         "Identidad o metadatos de Nubaria inesperados")
    if r["visibility"]=="public" and r.get("since"):
        return None
    need(r["visibility"]=="private", "Visibilidad previa desconocida")
    r.update(visibility="public", since=(now+timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    Policy.model_validate(p)
    return (json.dumps(p,indent=2,ensure_ascii=False)+"\n").encode()


def put(target, content, like, *, new=False):
    st=like.stat()
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as t:
        tmp=Path(t.name)
        try:
            t.write(content); t.flush()
            os.fchown(t.fileno(),st.st_uid,st.st_gid)
            os.fchmod(t.fileno(),st.st_mode & 0o777)
            os.fsync(t.fileno())
            if new: os.link(tmp,target)
            else: os.replace(tmp,target)
        finally: tmp.unlink(missing_ok=True)


def run(apply):
    base=Path(__file__).resolve().parents[2]
    cat=CONF/"material-nubaria/sonidos.json"
    rules=CONF/"rutas.json"
    wav=cat.with_name("pasitos-publico.wav")
    src=base/CODE; dst=APP/CODE
    for p in (src,dst,cat,rules):
        need(p.resolve()==p and p.is_file(),f"Ruta inesperada: {p}")
    with ExitStack() as stack:
        # Los locks de la VPS ya existen. No crear locks privados de root.
        for path in (Path("/run/lock/viralgen-instalacion.lock"),DATA/"produccion.lock",DATA/"publish.lock"):
            f=stack.enter_context(path.open("rb"))
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        current=sha256_file(dst); new_code=sha256_file(src)
        need(current in {OLD_CODE,new_code},"Versión instalada distinta; se conserva")
        raw=rules.read_bytes()
        new_rules=transition(raw,datetime.now(timezone.utc))
        catalog=SoundAssetsFile.model_validate_json(cat.read_bytes())
        need(len(catalog.assets)==1 and not catalog.scene_cues, "Catálogo distinto")
        a,=catalog.assets
        need(a.asset_id=="nubaria_instrumental" and a.kind=="music","Activo inesperado")
        old=a.sha256==OLD_MUSIC and Path(a.path)==cat.with_name("instrumental.wav")
        good=a.sha256==NUBARIA_MUSIC_SHA and Path(a.path)==wav
        need(old or good,"No se reconoce la música.")
        need(sha256_file(Path(a.path))==a.sha256,"El WAV no coincide con su ficha")
        present=os.path.lexists(wav)
        if present:
            need(wav.resolve()==wav and wav.is_file() and sha256_file(wav)==NUBARIA_MUSIC_SHA,"Otro archivo ocupa el destino")
        if new_rules is None:
            need(good and current==new_code,"La ruta pública anterior no coincide con la instalación esperada")
            print("NUBARIA_PUBLICA_YA_CONFIGURADA");return
        if not apply:
            print("PLAN_OK | futuros cuentos en público | para niños | Pasitos en el musgo | no se inicia ninguna subida")
            return
        if not present:
            with tempfile.TemporaryDirectory() as td:
                tmp=Path(td)/"audio.wav"; compose(tmp)
                need(sha256_file(tmp)==NUBARIA_MUSIC_SHA,"La pista generada difiere de la documentada")
                put(wav,tmp.read_bytes(),cat,new=True)
        if current!=new_code: put(dst,src.read_bytes(),dst)
        if old:
            a.path=str(wav); a.sha256=NUBARIA_MUSIC_SHA
            a.license_note="Pasitos en el musgo. Composición sintetizada para Nubaria Cuentos, incluida distribución pública y monetización; sin muestras externas."
            put(cat,catalog.model_dump_json(indent=2).encode(),cat)
        # La política pública siempre se instala al final.
        put(rules,new_rules,rules)
        print("NUBARIA_PUBLICA_CONFIGURADA | solo nuevos trabajos | 0 subidas iniciadas")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--aplicar",action="store_true")
    try:
        run(p.parse_args().aplicar)
    except BlockingIOError:
        raise SystemExit("VPS_OCUPADA: espera a que acabe el trabajador y repite el mismo comando.")
    except (OSError,ValueError) as exc:
        raise SystemExit(str(exc))
