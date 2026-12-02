"""Traslada la referencia probada de Lumi y reanuda el mismo media_run."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from viralgen.config import Settings
from viralgen.diskutil import sha256_file
from viralgen.media.pipeline import MediaJobRequest, MediaPipeline
from produccion_programada import producir_desde_voz

KEY = "serie-infantil_cuentos-2026-11-29"
LEGACY = Path("/root/viralgen-datos/media-cache/real")
MARK = "cache-lumi-v1:" + KEY


def require(ok, message):
    if not ok:
        raise ValueError(message)


def relocate(db, data, source):
    """Solo cambia punteros al mismo blob auténtico, tras copiarlo sin sobrescribir."""
    cache = data / "media-cache" / "real"
    digest = sha256_file(source)
    rows = db.execute("SELECT id,path,sha256 FROM media_references WHERE simulation=0 AND character_id='lumi'").fetchall()
    require(len(rows) == 1 and rows[0][2] == digest, "Referencia de Lumi distinta o ambigua.")
    ident, path, _ = rows[0]
    old = Path(path)
    require(old.parent.parent in (LEGACY, cache) and re.fullmatch(r"[a-f0-9]{64}\.jpeg", old.name)
            and old.parent.name == old.name[:2], "Ruta de referencia no reconocida.")
    target = cache / old.parent.name / old.name
    require(target.resolve() == target, "Destino con enlace simbolico.")
    keys = db.execute("SELECT cache_key,path,sha256 FROM media_assets WHERE simulation=0 AND cache_key=?", (old.stem,)).fetchall()
    require(all(Path(p) in (LEGACY / old.parent.name / old.name, target) and h == digest for _,p,h in keys),
            "El indice de cache no coincide con la referencia.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            tmp = Path(f.name)
        try:
            with tmp.open("wb") as out, source.open("rb") as src:
                import shutil
                shutil.copyfileobj(src, out)
                out.flush()
                os.fsync(out.fileno())
            require(sha256_file(tmp) == digest, "Copia incompleta.")
            try:
                os.link(tmp, target)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    require(target.is_file() and sha256_file(target) == digest, "Ya existe otro contenido en el destino.")
    db.execute("UPDATE media_references SET path=? WHERE id=? AND path=? AND sha256=?", (str(target),ident,path,digest))
    for k,p,h in keys:
        db.execute("UPDATE media_assets SET path=? WHERE cache_key=? AND path=? AND sha256=?", (str(target),k,p,h))
    return target


def inputs(db, data):
    rows = db.execute("""SELECT m.job_id,m.media_run_id,m.voice_run_id,v.script_path,m.script_sha256,m.voice_sha256
      FROM media_runs m JOIN voice_runs v ON v.voice_run_id=m.voice_run_id AND v.job_id=m.job_id
      JOIN jobs j ON j.job_id=m.job_id WHERE j.job_key=? AND m.media_key=? AND v.voice_key=?
      AND m.simulation=0 AND j.simulation=0 AND v.simulation=0 AND m.status='running' AND v.status='ready'""",
      (KEY,KEY,KEY+"-ritmo-1")).fetchall()
    require(len(rows)==1,"No hay una ejecucion de medios interrumpida con la voz editada.")
    job,rid,vid,script,sh,vh=rows[0]
    require(db.execute("SELECT COUNT(*) FROM media_runs WHERE job_id=?",(job,)).fetchone()[0]==1,"Varias ejecuciones de medios.")
    for table in ("media_requests","media_unknown_outcomes","media_tasks","render_runs"):
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
            require(not db.execute(f"SELECT 1 FROM {table} WHERE job_id=? LIMIT 1",(job,)).fetchone(),
                    "Ya hay actividad en " + table + ". No se inicia otra compra.")
    folder=data/"jobs"/job
    script=Path(script)
    voice=folder/"voice"/vid/"voice.json"
    require(script.resolve().parent==folder and voice.resolve()==voice and
            sha256_file(script)==sh and sha256_file(voice)==vh,"Han cambiado las entradas de la ejecucion.")
    return script,voice,rid


def run(settings, phase, source):
    data=Path(settings.data_dir).resolve(strict=True)
    def conn(name):
        return sqlite3.connect((data/name).as_uri()+"?mode=rw",uri=True,isolation_level=None)
    with closing(conn("produccion-periodica.sqlite3")) as ledger, closing(conn("viralgen.sqlite3")) as db:
        state=ledger.execute("SELECT estado,etapa FROM episodios WHERE clave=?",(KEY,)).fetchone()
        marked=ledger.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reanudaciones'").fetchone()
        if state!=("blocked","medios") or (marked and ledger.execute("SELECT 1 FROM reanudaciones WHERE clave=?",(MARK,)).fetchone()):
            return {"estado":"SIN_REENVIO","episodio":state}
        script,voice,rid=inputs(db,data)
        db.execute("BEGIN IMMEDIATE")
        target=relocate(db,data,source)
        db.commit()
        plan=MediaPipeline(settings,MediaJobRequest(script,voice,KEY)).preflight()
        require(plan["can_run"] and not plan["blocked"] and plan["references"]=={"lumi":"reusable"}
                and not plan["video_scene_count"] and len(plan["scenes"])==7,"Preflight distinto del esperado: "+str(plan.get("issues",[])))
        if phase=="preparar":
            return {"estado":"CACHE_LUMI_VERIFICADA","sha256":sha256_file(target),"media_run_id":rid,
                    "escenas":len(plan["scenes"]),"peticiones_nuevas":0}
        ledger.execute("BEGIN IMMEDIATE")
        ledger.execute("CREATE TABLE IF NOT EXISTS reanudaciones(clave TEXT PRIMARY KEY)")
        ledger.execute("INSERT INTO reanudaciones VALUES(?)",(MARK,))
        require(ledger.execute("UPDATE episodios SET estado='started' WHERE clave=? AND estado='blocked' AND etapa='medios'",(KEY,)).rowcount==1,"El episodio cambio.")
        ledger.commit()
        try:
            render=producir_desde_voz(ledger,KEY,data,str(script),str(voice))
        except Exception:
            ledger.execute("UPDATE episodios SET estado='blocked' WHERE clave=?",(KEY,))
            raise
        ledger.execute("UPDATE episodios SET estado='ready' WHERE clave=?",(KEY,))
        return {"estado":"MONTAJE_LISTO","render":render}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("fase",choices=["preparar","medios"])
    args=p.parse_args()
    print(json.dumps(run(Settings(), args.fase, Path(__file__).with_name("lumi.jpg"))))
