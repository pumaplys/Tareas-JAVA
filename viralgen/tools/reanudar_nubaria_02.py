"""Recuperación puntual de la caja de Lumi. No genera ideas ni guion."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from produccion_programada import producir_medios
from viralgen import revision
from viralgen.config import Settings
from viralgen.storage import ProcessLock, Storage
from viralgen.textutil import sha256_text

KEY = "serie-infantil_cuentos-2026-11-29"
PROMISE = "Una prueba sencilla y una observación revelan cómo ordenar la caja."
ORIGINAL = "Lumi dejó la caja en su estante, contenta de haber probado y ordenado paso a paso."
CLOSING = "Paso a paso, Lumi aprendió a ordenar su caja: los pañuelos en fila, no en torre."
NOTE = "La prueba de la caja vacía y la altura de los pañuelos explican por qué colocarlos en fila."
TOOL = "recuperacion-caja-v1"


def exigir(condicion, motivo):
    if not condicion:
        raise ValueError(motivo)


def preparar(settings, data, apply):
    with ProcessLock(data / "worker.lock"), Storage(data) as db:
        opts = dict(storage=db, revised_by="revision-editorial", tool=TOOL, note=NOTE)
        plan = revision.build_plan(settings=settings, job_key=KEY,
                                  edits=[revision.Edit("s7", "narration_text", CLOSING)], **opts)
        job_id = plan.job["job_id"]
        original = (data / "jobs" / job_id / "script.json").resolve(strict=True)
        exigir(plan.original_path.resolve(strict=True) == original and json.loads(original.read_bytes()) == db.load_script(job_id),
               "El original en disco no coincide con la base de datos.")
        scenes = plan.original.scenes
        exigir(plan.profile_id == "infantil_cuentos" and not plan.original.simulation
               and plan.promise == PROMISE and scenes[-1].scene_id == "s7"
               and scenes[-1].narration_text == ORIGINAL and plan.before["production_status"] == "needs_review"
               and len(plan.before["warnings"]) == 1 and "cierre_sin_promesa" in plan.before["warnings"][0],
               "El borrador o el aviso no coincide con la revisión editorial.")
        preview = revision.describe(plan, applied=False)
        exigir(not preview["issues"] and not plan.after["warnings"]
               and plan.after["production_status"] == "ready_for_production"
               and preview["admission_for_voice_if_exported"]["admissible_for_media"]
               and plan.after["word_count"] == plan.before["word_count"]
               and plan.after["estimated_duration_s"] == plan.before["estimated_duration_s"],
               "La revisión no supera la validación completa o cambia la duración.")
        for table in ("voice_runs", "media_runs", "render_runs"):
            cx = db.connect()
            if cx.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                exigir(not cx.execute(f"SELECT 1 FROM {table} WHERE job_id=? LIMIT 1", (job_id,)).fetchone(),
                       "Ya existe una etapa posterior; no se repite.")
        if not apply:
            return None
        result = revision.apply(plan, **opts)
        path = Path(result["revision_path"]).resolve(strict=True)
        exigir(path.parent == original.parent and result["admission_for_voice"]["admissible_for_media"]
               and sha256_text(json.dumps(json.loads(path.read_bytes()), ensure_ascii=False, sort_keys=True)) == result["revision_sha256"],
               "La revisión guardada no coincide con el registro.")
        return str(path)


def recuperar(settings, apply=False):
    data = Path(settings.data_dir).resolve(strict=True)
    # El lanzador comparte produccion.lock con el productor semanal.
    uri = (data / "produccion-periodica.sqlite3").as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as ledger:
        row = ledger.execute("SELECT estado,etapa FROM episodios WHERE clave=?", (KEY,)).fetchone()
        if row != ("blocked", "guion"):
            return {"state":"sin_reenvio","registro":row}
        script = preparar(settings, data, apply)
        if not apply:
            return {"state":"revision_admisible","llamadas":0}
        reserved = ledger.execute("UPDATE episodios SET estado='started',etapa='revision_admitida' "
                                  "WHERE clave=? AND estado='blocked' AND etapa='guion'", (KEY,)).rowcount
        exigir(reserved == 1, "Otra ejecución ya reclamó este episodio.")
        try:
            render = producir_medios(ledger, KEY, data, script)
        except Exception:
            ledger.execute("UPDATE episodios SET estado='blocked' WHERE clave=?", (KEY,))
            raise
        ledger.execute("UPDATE episodios SET estado='ready' WHERE clave=?", (KEY,))
        return {"state":"ready","render":render,"guion_regenerado":False}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true")
    print(json.dumps(recuperar(Settings(),p.parse_args().apply), ensure_ascii=False))
