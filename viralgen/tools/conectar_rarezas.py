#!/usr/bin/env python3
"""Vincula ambas rutas SOLO si las dos cuentas externas pertenecen a Rarezas."""
import argparse
import grp
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from viralgen.publish.autocollect import Policy, Rule
from viralgen.publish.buffer_route import channels, check_channel, staging_backend

def setup(path, apply, *, expected=None):
    p=Policy.model_validate_json(path.read_bytes())
    staging_backend()
    found=channels()
    new=[]
    for service,platform,alias in (("instagram","instagram_reels","rarezas_ig"),("tiktok","tiktok","rarezas_tk")):
        matches=[c for c in found if c["service"]==service and c["name"].lower().lstrip("@")=="rarezasalminuto"]
        if len(matches)!=1: raise ValueError("Falta una cuenta unica @rarezasalminuto para "+service)
        c,=matches
        if expected is not None and (c["id"], c["serviceId"], c["type"]) != expected[service]:
            raise ValueError("La identidad del canal cambió: "+service)
        r=Rule(profile="curiosidades_corto",channel="curiosidades",platform=platform,
               alias=alias,account_id=c["serviceId"],visibility="public",audience="not_made_for_kids",
               disclosure="contains_realistic_synthetic_media",transport="buffer",
               buffer_channel=c["id"],handle="rarezasalminuto")
        check_channel(r, found)
        existing=[v for v in p.routes if v.profile==r.profile and v.platform==r.platform]
        if existing and (len(existing)!=1 or existing[0].model_dump(exclude={"since"}) != r.model_dump(exclude={"since"})): raise ValueError("Ruta preexistente distinta para "+service)
        if not existing: new.append(r.model_copy(update={"since":datetime.now(timezone.utc)}))
    cfg=Policy(new_jobs_since=p.new_jobs_since,routes=p.routes+new)
    if apply and new:
        fd,name=tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd,"w") as f:
                os.fchown(f.fileno(),0,grp.getgrnam("viralgen").gr_gid)
                os.fchmod(f.fileno(),0o640)
                f.write(cfg.model_dump_json(indent=2)+"\n"); f.flush(); os.fsync(f.fileno())
            os.replace(name,path)
        finally: Path(name).unlink(missing_ok=True)
    return {"rutas_nuevas":[r.platform.value for r in new],"guardado":bool(new and apply),"videos_enviados":0}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--apply",action="store_true")
    args=p.parse_args()
    print(json.dumps(setup(Path("/etc/viralgen/rutas.json"),args.apply)))
