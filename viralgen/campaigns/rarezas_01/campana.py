"""Un MP4 por episodio; los dos recibos pertenecen a ese mismo trabajo real."""
import argparse
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
ACCOUNTS = {
    "instagram_reels": ("17841458871536940", "6b10b2768541f09ecb268458"),
    "tiktok": ("_000R0K2UVPo4B2cV0aG0jXN0jr_xz6-nwQe", "6b10b2ef8541f09ecb26945a"),
}


def key(day):
    return "serie-curiosidades_corto-" + day.isoformat()


def rows(base, name, table, sql, args):
    p = base / name
    if not p.is_file():
        return []
    with closing(sqlite3.connect(p.as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            return []
        return db.execute(sql, args).fetchall()


def estado(data, day):
    k = key(day)
    ledger = rows(data, "produccion-periodica.sqlite3", "episodios",
                  "SELECT estado, etapa FROM episodios WHERE clave=?", (k,))
    receipts = rows(data, "viralgen.sqlite3", "buffer_outbox", """
        SELECT b.platform,b.account,b.channel,b.state,b.link FROM buffer_outbox b
        JOIN jobs j ON j.job_id=b.job WHERE j.job_key=? AND j.simulation=0 AND j.profile_id='curiosidades_corto'
        """, (k,))
    redes = {p: {"estado": "sin_recibo"} for p in ACCOUNTS}
    for p, account, channel, state, link in receipts:
        if ACCOUNTS.get(p) == (account, channel):
            redes[p] = {"estado": state, "enlace": link}
    return {"clave": k, "produccion": ledger[0] if ledger else None, "redes": redes,
            "ambas_entregadas": all(r["estado"] == "delivered" and r.get("enlace") for r in redes.values())}


def seleccionar(data, start, today, total):
    for i in range(total):
        day = start + timedelta(days=7*i)
        if today < day:
            return {"estado": "esperando_fecha", "fecha": day.isoformat()}
        old = estado(data, day)
        if old["ambas_entregadas"]:
            continue
        if old["produccion"] or any(x["estado"] != "sin_recibo" for x in old["redes"].values()):
            return {"estado": "episodio_registrado", **old}
        if today >= day + timedelta(days=7):
            return {"estado": "ventana_de_produccion_vencida", "clave": key(day)}
        if today.weekday() != start.weekday():
            return {"estado": "fuera_del_dia_semanal", "clave": key(day)}
        return i, day
    return {"estado": "serie_completa"}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--estado", action="store_true")
    args = p.parse_args()
    base = Path(os.environ.get("VIRALGEN_DATA_DIR", "/var/lib/viralgen")).resolve()
    start = date.fromisoformat((ROOT/"inicio").read_text().strip())
    catalog = json.loads((ROOT/"catalogo.json").read_bytes())
    if args.estado:
        result = [dict(tema=x["id"], **estado(base, start+timedelta(days=7*i))) for i,x in enumerate(catalog)]
    else:
        slot = seleccionar(base, start, datetime.now(ZoneInfo("Europe/Madrid")).date(), len(catalog))
        if isinstance(slot, dict):
            result = slot
        else:
            from produccion_programada import Campaign, run
            i, day = slot
            topic = catalog[i]
            brief = (topic["tema"] + " Público general. Usa solo los hechos del catálogo. "
                     "Cinco escenas de imagen, alrededor de 83 palabras en total. Resuelve la pregunta "
                     "en el cierre. Prepara textos para Reels y TikTok y menciona NASA como fuente.")
            campaign = Campaign(profile="curiosidades_corto", brief=brief, duration=35,
                                weekdays={day.isoweekday()}, source_pack=ROOT/(topic["id"]+".json"))
            result = run(campaign, base, day, True)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
