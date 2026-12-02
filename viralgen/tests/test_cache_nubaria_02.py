import hashlib
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import pytest


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path("tools").resolve()))
    import cache_nubaria_02 as r
    from viralgen.media.storage import MEDIA_SCHEMA_SQL
    p=tmp_path
    source=p/"lumi.jpg"
    source.write_bytes(b"referencia de prueba")
    h=hashlib.sha256(source.read_bytes()).hexdigest()
    k="38"+"e"*62
    old=r.LEGACY/k[:2]/(k+".jpeg")
    target=p/"media-cache"/"real"/k[:2]/old.name
    db=sqlite3.connect(p/"viralgen.sqlite3")
    db.executescript(MEDIA_SCHEMA_SQL)
    db.execute("""INSERT INTO media_references(set_id,character_id,simulation,path,sha256,width,height,provenance_json,created_at)
                  VALUES('set','lumi',0,?,?,720,1280,'{}','2026')""",(str(old),h))
    db.execute("INSERT INTO media_assets VALUES(?,'image',0,?,?,720,1280,'{}','2026','2026')",(k,str(old),h))
    db.commit()
    yield r,db,p,source,target,old
    db.close()


@pytest.mark.parametrize("fail",["damaged","different_target","ok"])
def test_migration(case,fail):
    r,db,data,source,target,old=case
    if fail=="damaged":
        source.write_bytes(b"otra")
    if fail=="different_target":
        target.parent.mkdir(parents=True)
        target.write_bytes(b"otra")
    if fail=="ok":
        for _ in range(2):
            assert r.relocate(db,data,source)==target
            assert target.read_bytes()==source.read_bytes()
        expected=target
    else:
        with pytest.raises(ValueError):
            r.relocate(db,data,source)
        expected=old
    assert all(db.execute("SELECT path FROM "+table).fetchone()==(str(expected),)
               for table in ("media_assets","media_references"))


def test_reanuda_el_mismo_trabajo_solo_una_vez(case,monkeypatch):
    r,db,data,src,target,old=case
    key=r.KEY
    d=data/"jobs"/"j"
    v=d/"voice"/"v"/"voice.json"
    v.parent.mkdir(parents=True)
    s=d/"script.revision-1.json"
    for f in (v,s): f.write_bytes(b"{}")
    h=r.sha256_file(v)
    db.executescript("CREATE TABLE jobs (job_id,job_key,simulation); CREATE TABLE voice_runs(voice_run_id,job_id,voice_key,script_path,status,simulation);")
    db.execute("INSERT INTO jobs VALUES('j',?,0)",(key,))
    db.execute("INSERT INTO voice_runs VALUES('v','j',?,?,'ready',0)",(key+"-ritmo-1",str(s)))
    db.execute("""INSERT INTO media_runs(media_run_id,job_id,voice_run_id,media_key,fingerprint,simulation,status,script_sha256,voice_sha256,created_at,updated_at)
                  VALUES('same','j','v',?,'fp',0,'running',?,?,'x','x')""",(key,h,h))
    db.commit()
    with sqlite3.connect(data/"produccion-periodica.sqlite3") as ledger:
        ledger.execute("CREATE TABLE episodios(clave TEXT PRIMARY KEY, estado TEXT, etapa TEXT)")
        ledger.execute("INSERT INTO episodios VALUES(?,'blocked','medios')",(key,))
    cfg=SimpleNamespace(data_dir=data)
    calls=[]
    def plan(settings,req):
        assert req.media_key==key and req.script_path==s and req.voice_path==v
        return SimpleNamespace(preflight=lambda:dict(can_run=True,blocked=False,references={"lumi":"reusable"},video_scene_count=0,scenes=[1]*7))
    monkeypatch.setattr(r,"MediaPipeline",plan)
    def paid(ledger,k,d,script,voice):
        assert (k,script,voice)==(key,str(s),str(v))
        calls.append(k)
        raise ValueError("simulated failure")
    monkeypatch.setattr(r,"producir_desde_voz",paid)
    db.execute("INSERT INTO media_unknown_outcomes VALUES('op','j',NULL,'unknown','x')")
    db.commit()
    with pytest.raises(ValueError,match="media_unknown_outcomes"):
        r.run(cfg,"preparar",src)
    db.execute("DELETE FROM media_unknown_outcomes")
    db.commit()
    assert r.run(cfg,"preparar",src)["media_run_id"]=="same" and not calls
    with pytest.raises(ValueError,match="simulated failure"):
        r.run(cfg,"medios",src)
    assert r.run(cfg,"medios",src)["estado"]=="SIN_REENVIO" and calls==[key]
