"""Añade tres semanas a Rarezas sin iniciar el productor ni repetir entregas."""
import fcntl
import json
import os
import re
import tempfile
from pathlib import Path

from viralgen.evidence import SourcePack, usable_facts

HERE = Path(__file__).resolve().parent
DST = Path("/etc/viralgen/rarezas-v1")


def ampliar(dst, gid):
    original, extra = [json.loads((HERE / n).read_text()) for n in ("catalogo.json", "continuacion.json")]
    catalog = dst / "catalogo.json"
    if dst.is_symlink() or catalog.is_symlink() or (dst / "inicio").read_text().strip() != "2026-12-03":
        raise ValueError("Campaña o fecha inicial inesperada")
    actual = json.loads(catalog.read_bytes())
    completo = original + extra
    if actual not in (original, completo):
        raise ValueError("No se sustituye un catálogo distinto")
    ids = [e["id"] for e in completo]
    if len(set(ids)) != len(ids) or not all(re.fullmatch("[a-z]+", x) for x in ids):
        raise ValueError("Identificadores inválidos")
    salidas = {}
    for e in extra:
        pack = SourcePack.model_validate(dict(schema_version="1.0", pack_id="rarezas_"+e["id"],
            description="Hechos revisados para Rarezas al Minuto; fuente NASA Science.",
            facts=[dict(fact_id=f'{e["id"]}_{i}', claim_text=c, source_url=e["fuente"], source_title=e["titulo"],
                        evidence_excerpt=q, checked_at="2026-12-05T00:00:00Z", review_status="approved",
                        demo_only=False) for i,(c,q) in enumerate(e["hechos"], 1)]))
        if usable_facts(pack, simulation=False)[1]:
            raise ValueError("Fuente no admitida")
        p = dst / (e["id"]+".json")
        contenido = pack.model_dump_json(indent=2).encode()
        if p.is_symlink() or (p.exists() and p.read_bytes() != contenido):
            raise ValueError("Ya existe otra fuente: "+p.name)
        if not p.exists():
            salidas[p] = contenido
    if actual != completo:
        salidas[catalog] = (json.dumps(completo, ensure_ascii=False, indent=2)+"\n").encode()
    for path, data in salidas.items():  # catálogo siempre al final
        with tempfile.NamedTemporaryFile(dir=dst, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(data)
                f.flush()
                if os.fstat(f.fileno()).st_gid != gid:
                    os.fchown(f.fileno(), -1, gid)
                os.fchmod(f.fileno(), 0o640)
                os.fsync(f.fileno())
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
    return len(salidas)


if __name__ == "__main__":
    with open("/run/lock/viralgen-instalacion.lock", "a") as install, open("/var/lib/viralgen/produccion.lock", "r") as prod:
        fcntl.flock(install, fcntl.LOCK_EX)
        fcntl.flock(prod, fcntl.LOCK_EX)
        print("ARCHIVOS_ACTUALIZADOS:", ampliar(DST, DST.stat().st_gid))
