import importlib
import json
import shutil
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT/"campaigns/rarezas_01"


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(SRC))
    return importlib.import_module("campana"), importlib.import_module("instalar")


def test_material_publico_aceptado_por_los_modulos(tmp_path, modules, monkeypatch):
    from viralgen.evidence import load_source_pack, usable_facts
    from viralgen.voice.profiles import load_voice_profiles, SoundAssetsFile
    from viralgen.voice.audio import read_wav_info
    import hashlib
    _, inst = modules
    monkeypatch.setattr(inst, "DST", tmp_path)
    shutil.copyfile(SRC/"catalogo.json", tmp_path/"catalogo.json")
    inst.material(tmp_path)
    for name in ("venus","luna","saturno"):
        pack = load_source_pack(tmp_path/(name+".json"))
        good, bad = usable_facts(pack, simulation=False)
        assert not bad and len(good)==3 and all(str(f.source_url).startswith("https://science.nasa.gov/") for f in good)
    voices = load_voice_profiles(tmp_path/"voces.json")
    music = next(p.music_asset_id for p in voices.profiles if p.profile_id=="curiosidades_corto")
    asset = SoundAssetsFile.model_validate_json((tmp_path/"sonidos.json").read_bytes()).by_id()[music]
    wav = Path(asset.path)
    assert read_wav_info(wav).duration_s == 48 and hashlib.sha256(wav.read_bytes()).hexdigest()==asset.sha256


def test_semanas_y_recibos_separados(tmp_path, modules):
    from viralgen.publish.buffer_route import TABLE
    c, _ = modules
    start=date(2026,12,3); week=timedelta(days=7)
    assert c.seleccionar(tmp_path,start,start,3)==(0,start)
    with sqlite3.connect(tmp_path/"produccion-periodica.sqlite3") as ledger:
        ledger.execute("create table episodios(clave,estado,etapa)")
        ledger.execute("insert into episodios values(?, 'blocked','voz')",(c.key(start),))
    assert c.seleccionar(tmp_path,start,start+week,3)["estado"]=="episodio_registrado"
    with sqlite3.connect(tmp_path/"viralgen.sqlite3") as db:
        db.execute("create table jobs(job_key,job_id,simulation,profile_id)")
        db.execute(TABLE)
        for i in range(3):
            day=start+i*week
            db.execute("insert into jobs values (?,?,0,'curiosidades_corto')",(c.key(day),str(i)))
            for plat,(acc,ch) in c.ACCOUNTS.items():
                db.execute("insert into buffer_outbox(job, platform,account,channel,video,intent,state,link,created_at) values(?,?,?,?,?, '', 'delivered',?,'')",
                           (str(i),plat,acc,ch,str(i),"https://"+("www.instagram.com/reel/uno/" if plat=="instagram_reels" else "www.tiktok.com/@rarezasalminuto/video/123")))
                db.commit()
                if plat=="instagram_reels":
                    assert not c.estado(tmp_path,day)["ambas_entregadas"]
            assert c.estado(tmp_path,day)["ambas_entregadas"]
            if i<2:
                assert c.seleccionar(tmp_path,start,day,3)["estado"]=="esperando_fecha"
                assert c.seleccionar(tmp_path,start,day+week,3)==(i+1,day+week)
    assert c.seleccionar(tmp_path,start,start+3*week,3)=={"estado":"serie_completa"}
