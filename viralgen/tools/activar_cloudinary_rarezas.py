"""Alta única de Cloudinary y rutas futuras de Rarezas. No crea posts."""
import fcntl
import getpass
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import uuid

import httpx2
from conectar_rarezas import setup
from viralgen.diskutil import sha256_file
from viralgen.publish import cloudinary_stage as cl

ORG = "6b10b049ce3a960400b3a887"
EXPECTED = {"instagram": ("6b10b2768541f09ecb268458", "17841458871536940", "business"),
            "tiktok": ("6b10b2ef8541f09ecb26945a", "_000R0K2UVPo4B2cV0aG0jXN0jr_xz6-nwQe", "account")}
CONF = Path("/etc/viralgen")
APP = Path("/opt/viralgen-automatico")
PREVIOUS = {"src/viralgen/publish/buffer_route.py":"8d1e341096b4b508b55acb66bf720a8a933c8007281d268198420edb9f62aeca",
            "tools/conectar_rarezas.py":"a9720571fdd8e0713d5e76288e74faec3f05da237cb387408bd3c283cb49f949",
            "src/viralgen/publish/cloudinary_stage.py":None}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def private_env(path, names):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and stat.S_IMODE(st.st_mode)==0o600,
            f"Propietario o permisos inesperados: {path.name}")
    env = {}
    for line in path.read_text().splitlines():
        k, sep, v = line.partition("=")
        require(k in names and k not in env and sep and re.fullmatch(r"[a-zA-Z0-9._+/=-]+", v),
                f"Formato inesperado: {path.name}")
        env[k]=v
    require(set(env)==set(names),f"Faltan campos en {path.name}")
    return env


def write_file(path, data, mode, *, replace):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp=Path(f.name)
    try:
        with tmp.open("wb") as out:
            os.fchmod(out.fileno(),mode)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            os.replace(tmp,path)
        else:
            os.link(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def test_clip():
    pid = "viralgen-diagnostico/"+uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as td, cl.client() as c:
        p = Path(td)/"test.mp4"
        subprocess.run(["ffmpeg","-v","error","-nostdin","-f","lavfi","-i","color=c=blue:s=64x64:r=10",
                        "-t","1","-c:v","libx264","-pix_fmt","yuv420p","-movflags","+faststart",str(p)],check=True)
        print("Prueba Cloudinary:",pid,flush=True)
        try:
            cl.upload(c,p,sha256_file(p),pid)
        finally:
            # Una respuesta perdida puede haber creado este ID aleatorio.
            # No se borra nunca un activo de producción.
            cl.remove_probe(c,pid)
    print("CLOUDINARY_MP4_VERIFICADO_Y_BORRADO",flush=True)


def run():
    require(os.geteuid()==0 and sys.stdin.isatty(),"Ejecuta como root en una terminal SSH.")
    os.umask(0o077)
    pilot=private_env(CONF/"buffer-piloto.env",("BUFFER_API_KEY","BUFFER_ORGANIZATION_ID"))
    require(pilot["BUFFER_ORGANIZATION_ID"]==ORG,"La organización de Buffer no coincide.")
    dest=CONF/"buffer.env"
    exists=os.path.lexists(dest)
    if exists:
        env=private_env(dest,(*pilot,"VIRALGEN_BUFFER_HOSTING",*cl.NAMES))
        require(all(env.get(k)==v for k,v in pilot.items()) and env["VIRALGEN_BUFFER_HOSTING"]=="cloudinary",
                "buffer.env preexistente distinto; no se sobrescribe.")
    else:
        env=dict(pilot,VIRALGEN_BUFFER_HOSTING="cloudinary")
        env.update(zip(cl.NAMES,[input("Cloud name de Cloudinary: ").strip(),
                                 getpass.getpass("API key de Cloudinary (oculta): ").strip(),
                                 getpass.getpass("API secret de Cloudinary (oculto): ").strip()]))
    os.environ.update(env)
    cl.credentials()
    root=Path(__file__).resolve().parents[1]
    require(root!=APP,"Se requiere el checkout fijado.")
    pending=[]
    for rel,old in PREVIOUS.items():
        src,dst=root/rel,APP/rel
        require(dst.resolve()==dst and dst.parent.is_dir(),"Ruta instalada inesperada.")
        if dst.is_file() and sha256_file(dst)==sha256_file(src):
            continue
        require((dst.is_file() and old and sha256_file(dst)==old) or (not os.path.lexists(dst) and old is None),
                "Archivo instalado distinto; se conserva: "+rel)
        pending.append((src,dst))
    policy=CONF/"rutas.json"
    preview=setup(policy,False,expected=EXPECTED)
    if exists and not pending and not preview["rutas_nuevas"]:
        print("RAREZAS_YA_CONFIGURADA | 0 publicaciones"); return
    test_clip()
    for src,dst in sorted(pending,key=lambda pair: pair[1].name!="cloudinary_stage.py"):
        write_file(dst,src.read_bytes(),0o644,replace=dst.exists())
    if not exists:
        write_file(dest,"".join(k+"="+v+"\n" for k,v in env.items()).encode(),0o600,replace=False)
    print(json.dumps(setup(policy,True,expected=EXPECTED),ensure_ascii=False))
    print("RAREZAS_CLOUDINARY_LISTA | 0 publicaciones")


if __name__=="__main__":
    try:
        with open("/run/lock/viralgen-instalacion.lock","a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            run()
    except httpx2.HTTPError:
        sys.exit("Fallo de transporte Cloudinary. Comprueba el ID de diagnóstico en Media Library.")
    except (ValueError,OSError) as exc:
        sys.exit(str(exc))
