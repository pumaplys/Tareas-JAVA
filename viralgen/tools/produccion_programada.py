#!/usr/bin/env python3
"""Un episodio por campana y fecha local; los fallos no disparan otra compra."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class Campaign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: Literal["infantil_cuentos","curiosidades_corto"]
    brief: str = Field(min_length=20)
    weekdays: set[int] = Field(min_length=1)
    duration: int = Field(ge=15, le=90)
    source_pack: Path | None = None


def ejecutar_etapa(con, key, data, name, args, field, gate):
    con.execute("UPDATE episodios SET etapa=? WHERE clave=?",(name,key))
    p=subprocess.run([sys.executable,"-m","viralgen",*args],capture_output=True,text=True,check=False)
    if p.returncode: raise ValueError(f"{name}: exit_code={p.returncode}; no se repite automaticamente")
    r=json.loads(p.stdout)
    if r.get(gate) is not True or r.get("simulation") is not False or not r.get(field):
        raise ValueError(f"{name}: falta admision de produccion")
    path=Path(r[field]).resolve(strict=True)
    if not path.is_relative_to(data.resolve()): raise ValueError("Salida fuera de la cola de produccion")
    return str(path)


def producir_medios(con,key,data,script):
    inputs=["--script",script]
    voice=ejecutar_etapa(con,key,data,"voz",["voice","generate",*inputs,"--voice-key",key], "manifest_path","admissible_for_assembly")
    return producir_desde_voz(con,key,data,script,voice)


def producir_desde_voz(con,key,data,script,voice):
    inputs=["--script",script,"--voice",voice]
    media=ejecutar_etapa(con,key,data,"medios",["media","generate",*inputs,"--media-key",key],"manifest_path","admissible_for_assembly")
    return ejecutar_etapa(con,key,data,"montaje",["render","generate",*inputs,"--media",media,"--render-key",key],"manifest_path","admissible_for_publisher")


def run(campaign, data, day, apply):
    if day.isoweekday() not in campaign.weekdays:
        return {"state":"off_schedule"}
    key=f"serie-{campaign.profile}-{day.isoformat()}"
    if campaign.profile=="curiosidades_corto" and (not campaign.source_pack or not campaign.source_pack.is_file()):
        raise ValueError("Falta el catalogo de hechos de Rarezas")
    if not apply:
        return {"state":"plan","job_key":key,"paid_calls":0}
    for name in ("OPENAI_API_KEY","OPENAI_MODEL","OPENAI_IMAGE_MODEL","ELEVENLABS_API_KEY","ELEVENLABS_MODEL_ID","ELEVENLABS_VOICE_ID"):
        if not os.environ.get(name): raise ValueError("Falta "+name)
    data.mkdir(parents=True,exist_ok=True)
    con=sqlite3.connect(data/"produccion-periodica.sqlite3",isolation_level=None)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS episodios (clave TEXT PRIMARY KEY, estado TEXT, etapa TEXT)")
        if not con.execute("INSERT OR IGNORE INTO episodios VALUES(?,'started','generate')",(key,)).rowcount:
            return {"state":"already_recorded","job_key":key,"record":con.execute("SELECT estado,etapa FROM episodios WHERE clave=?",(key,)).fetchone()}
        args=["generate","--profile",campaign.profile,"--topic",campaign.brief,
              "--duration",str(campaign.duration),"--job-key",key]
        if campaign.source_pack: args.extend(["--source-pack",str(campaign.source_pack)])
        try:
            script=ejecutar_etapa(con,key,data,"guion",args,"script_path","admissible_for_media")
            render=producir_medios(con,key,data,script)
        except Exception:
            con.execute("UPDATE episodios SET estado='blocked' WHERE clave=?",(key,))
            raise
        con.execute("UPDATE episodios SET estado='ready' WHERE clave=?",(key,))
        return {"job_key":key,"state":"ready","render":render}
    finally: con.close()


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--campaign",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    args=p.parse_args()
    c=Campaign.model_validate_json(args.campaign.read_bytes())
    if not c.weekdays <= set(range(1,8)): p.error("weekdays debe contener dias ISO 1..7")
    day=datetime.now(ZoneInfo("Europe/Madrid")).date()
    result=run(c,Path(os.environ["VIRALGEN_DATA_DIR"]),day,args.apply)
    print(json.dumps(result,ensure_ascii=False))

if __name__=="__main__":
    main()
