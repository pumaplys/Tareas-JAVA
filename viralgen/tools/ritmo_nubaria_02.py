"""Recuperación de Nubaria 02. La primera fase no tiene transporte de voz."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from produccion_programada import producir_desde_voz
from viralgen.config import Settings
from viralgen.diskutil import sha256_file
from viralgen.voice.pacing import edit, require
from viralgen.voice.admission import check_voice_admission
from viralgen.voice.schemas import VoiceManifest

KEY="serie-infantil_cuentos-2026-11-29"
EDIT=KEY+"-ritmo-1"
PAUSAS=dict(s1=350,s2=450,s3=750,s4=700,s5=400,s6=350,s7=0)


def run(settings, phase):
    data=Path(settings.data_dir).resolve(strict=True)
    with closing(sqlite3.connect((data/"produccion-periodica.sqlite3").as_uri()+"?mode=rw",uri=True,isolation_level=None)) as ledger, closing(sqlite3.connect((data/"viralgen.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        state=ledger.execute("SELECT estado,etapa FROM episodios WHERE clave=?",(KEY,)).fetchone()
        if state != ("blocked","voz"):
            return {"estado":"SIN_REENVIO","registro":state}
        row=db.execute("""SELECT v.job_id,v.voice_run_id,v.script_path FROM voice_runs v JOIN jobs j USING(job_id)
            WHERE j.job_key=? AND j.profile_id='infantil_cuentos' AND v.voice_key=? AND v.simulation=0 AND j.simulation=0""",(KEY,KEY)).fetchone()
        require(row,"Voz original no identificada.")
        job,vid,script=row
        script=Path(script)
        folder=data/"jobs"/job
        original=folder/"voice"/vid/"voice.json"
        m=VoiceManifest.model_validate_json(original.read_bytes())
        require(m.job_id==job and m.voice_run_id==vid and not m.simulation and m.provider.name=="elevenlabs"
                and m.provider.voice_id=="ByzPpv6d6pT90CCpgb7k" and 42.275<m.master.actual_duration_s<42.279
                and script.parent==folder and sha256_file(script)==m.source.source_script_sha256
                and m.usage.requests_total==7, "El episodio no coincide con las medidas del piloto.")
        for table in ("media_runs","render_runs"):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                require(not db.execute(f"SELECT 1 FROM {table} WHERE job_id=? LIMIT 1",(job,)).fetchone(),"Ya hay una etapa posterior.")
        if phase=="editar":
            voice=edit(settings,script,original,PAUSAS,EDIT)
            v=VoiceManifest.model_validate_json(voice.read_bytes())
            require(any(c.cue_type.value=="music" for c in v.sound.cues),"Falta la música.")
            return {"estado":"VOZ_EDITADA_VERIFICADA","duracion_s":v.master.actual_duration_s,"nuevas_peticiones_voz":v.usage.requests_this_run}
        voice_row=db.execute("SELECT voice_run_id FROM voice_runs WHERE voice_key=? AND job_id=? AND status='ready' AND simulation=0",(EDIT,job)).fetchone()
        require(voice_row,"No hay edición admitida.")
        voice=folder/"voice"/voice_row[0]/"voice.json"
        require(check_voice_admission(script_path=script,manifest_path=voice,settings=settings).admissible_for_assembly,"La edición perdió la admisión.")
        got=ledger.execute("UPDATE episodios SET estado='started', etapa='voz_editada' WHERE clave=? AND estado='blocked' AND etapa='voz'",(KEY,)).rowcount
        require(got==1,"Otro proceso ya reservó el episodio.")
        try:
            render=producir_desde_voz(ledger,KEY,data,str(script),str(voice))
        except Exception:
            ledger.execute("UPDATE episodios SET estado='blocked' WHERE clave=?",(KEY,))
            raise
        ledger.execute("UPDATE episodios SET estado='ready' WHERE clave=?",(KEY,))
        return {"estado":"ready","render":render}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("fase",choices=["editar","continuar"])
    print(json.dumps(run(Settings(),p.parse_args().fase)))
