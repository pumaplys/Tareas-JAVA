import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import pytest
from conftest import publish_sources
from viralgen.storage import Storage
from viralgen.publish import autocollect as a, buffer_route as b
from viralgen.publish.accounts import Account
from viralgen.publish.admission import PublishAdmissionReport
from viralgen.publish.storage import PublishStorage
from viralgen.schemas.common import Platform

YT=dict(profile="infantil_cuentos",channel="infantil",platform="youtube_shorts",alias="nubaria",
        account_id="UCexample",visibility="private",audience="made_for_kids",disclosure="contains_realistic_synthetic_media")
def buff(net):
    return a.Rule(**dict(YT,platform=net,profile="curiosidades_corto",channel="curiosidades",
        audience="not_made_for_kids",visibility="public",handle="rarezasalminuto",account_id="external",
        buffer_channel="bc1",transport="buffer"))
def info(rule):
    return dict(id="bc1",service="tiktok" if rule.platform==Platform.TIKTOK else "instagram",
                type="business",name="@rarezasalminuto",serviceId="external",
                isQueuePaused=False,isLocked=False,isDisconnected=False)

@pytest.mark.parametrize("net", ["instagram_reels","tiktok"])
def test_buffer_entrega_y_no_confunde_id_interno_con_publicacion(net,settings,monkeypatch):
    rule=buff(net)
    with Storage(settings.data_dir) as db:
        store=PublishStorage(db);store.migrate(); db.connect().execute(b.TABLE)
        monkeypatch.setattr(b,"channels",lambda:[info(rule)])
        monkeypatch.setattr(b,"stage",lambda *args:"https://storage.example/asset")
        calls=[]
        def api(query,vars):
            calls.append(vars["input"])
            return {"createPost":{"__typename":"PostActionSuccess","post":{"id":"buffer1","channelId":"bc1"}}}
        monkeypatch.setattr(b,"gql",api)
        assert b.deliver(db,store,{"job_id":"j"},rule,b.Video(None,"a"*64,"contenido"),"politica",settings)=="waiting_remote"
        row=db.connect().execute("select * from buffer_outbox").fetchone()
        assert not row["link"] and row["provider_id"]=="buffer1"
        service=info(rule)["service"]
        assert calls[0]["schedulingType"]=="automatic" and calls[0]["metadata"][service]["isAiGenerated"]
        if service=="instagram": assert calls[0]["metadata"]["instagram"]["type"]=="reel"
        link="https://www.tiktok.com/@rarezasalminuto/video/123" if service=="tiktok" else "https://www.instagram.com/reel/abcd/"
        for mode,result in (("notification","needs_review"),("automatic","delivered")):
            monkeypatch.setattr(b,"gql",lambda *args:{"post":dict(id="buffer1",channelId="bc1",status="sent",schedulingType=mode,externalLink=link)})
            assert b.poll(db,row)==result

def test_respuesta_perdida_no_emite_segunda_mutacion(settings,monkeypatch):
    import sqlite3
    rule=buff("tiktok")
    with Storage(settings.data_dir) as db:
        store=PublishStorage(db);store.migrate();db.connect().execute(b.TABLE)
        monkeypatch.setattr(b,"channels",lambda:[info(rule)])
        monkeypatch.setattr(b,"stage",lambda *args:"https://s.example/media")
        mutations=[]
        def lost(*args):
            mutations.append(1); raise TimeoutError()
        monkeypatch.setattr(b,"gql",lost)
        args=(db,store,{"job_id":"job"},rule,b.Video(None,"a"*64,"caption"),"auto",settings)
        with pytest.raises(TimeoutError): b.deliver(*args)
        with pytest.raises((sqlite3.IntegrityError,b.BufferError)): b.deliver(*args)
        assert mutations==[1]
        assert db.connect().execute("select state from buffer_outbox").fetchone()[0]=="needs_review"

@pytest.mark.parametrize("change",[dict(serviceId="other"),dict(type="profile"),dict(isDisconnected=True),dict(name="nubaria")])
def test_no_despacha_canal_incorrecto(change):
    rule=buff("instagram_reels")
    with pytest.raises(b.BufferError): b.check_channel(rule,[dict(info(rule),**change)])

def test_youtube_usa_admision_real_y_no_precisa_operador(tmp_path,settings,monkeypatch):
    script=Path(__file__).parents[1]/"examples/ejemplo_cuento_infantil.json"
    s=publish_sources(profile_id="infantil_cuentos",channel="infantil")
    s.script.path=str(script)
    r=PublishAdmissionReport(sources=s,contract_valid=True,targets=(Platform.YOUTUBE_SHORTS,),
                             checks={"origen_de_produccion":True})
    monkeypatch.setattr(a,"paths",lambda *args:{"script_path":script})
    monkeypatch.setattr(a,"check_publication_admission",lambda **kw:r)
    rule=a.Rule(**YT)
    args=({"job_id":s.job_id,"render_run_id":s.render_run_id},rule,tmp_path,
          {"nubaria":Account("nubaria",rule.platform,rule.account_id)},settings,datetime.now(timezone.utc))
    plan=a.prepare(*args)
    assert not plan.destinations[0].pending_requirements
    assert plan.destinations[0].requested_visibility=="private"
    r.checks["origen_de_produccion"]=False
    with pytest.raises(a.ViralgenError): a.prepare(*args)

def test_recogida_vacia_no_usa_red(settings):
    policy=a.Policy(new_jobs_since=datetime.now(timezone.utc),routes=[YT])
    assert a.collect(settings,policy,True)["results"]==[]

def test_colector_integra_autorizacion_cola_y_repeticion(settings,monkeypatch):
    from viralgen.render.storage import RenderStorage
    from viralgen.publish.queue import publication_id_for
    base=settings.data_dir
    sources=publish_sources(profile_id="infantil_cuentos",channel="infantil")
    job,run=sources.job_id,sources.render_run_id
    rule=a.Rule(**YT)
    file=Path(__file__).parents[1]/"examples/ejemplo_cuento_infantil.json"
    sources.script.path=str(file)
    with Storage(base) as db:
        RenderStorage(db).migrate()
        con=db.connect()
        con.execute("""INSERT INTO jobs(job_id,job_key,command,profile_id,channel,simulation,fingerprint,request_json,status,created_at,updated_at)
                       VALUES(?, 'k','generate',?,?,0,'f','{}','ready','2026-11-29T10:00:00Z','2026-11-29T10:00:00Z')""",
                    (job,rule.profile,rule.channel))
        con.execute("""INSERT INTO render_runs(render_run_id,job_id,voice_run_id,media_run_id,render_key,fingerprint,render_mode,simulation,
                     status,render_status,script_sha256,voice_sha256,media_sha256,created_at,updated_at)
                     VALUES(?,?,'v','m','k','f','production',0,'completed','ready','s','v','m','t','t')""",(run,job))
        con.execute("INSERT INTO render_exports VALUES(?,?,'x','h',1,'ready','t')",(run,job))
    monkeypatch.setattr(a,"paths",lambda *args:{"script_path":file})
    monkeypatch.setattr(a,"check_publication_admission",lambda **kw:PublishAdmissionReport(sources=sources,contract_valid=True,
                      targets=(rule.platform,),checks={"origen_de_produccion":True}))
    monkeypatch.setattr(a,"load_accounts",lambda s:{"nubaria":Account("nubaria",rule.platform,rule.account_id)})
    assert not a.collect(settings,a.Policy(routes=[rule],new_jobs_since="2026-11-30T00:00:00Z"), True)["results"]
    policy=a.Policy(routes=[rule],new_jobs_since="2026-11-27T00:00:00Z")
    assert a.collect(settings,policy,False)["results"][0]["state"]=="eligible"
    result=a.collect(settings,policy,True)
    assert result["results"][0]["state"]=="scheduled_local"
    assert a.collect(settings,policy,True)["results"]==[]
    with Storage(base) as db:
        auth=db.connect().execute("select * from publication_authorizations").fetchall()
        assert len(auth)==1 and auth[0]["operator_identity"]==result["actor"]
        dest=db.connect().execute("select * from publication_destinations").fetchone()
        assert dest["requested_visibility"]=="private" and dest["requests_used"]==0


def test_campana_no_compra_dos_veces_y_frena_si_falla_el_guion(tmp_path,monkeypatch):
    import importlib.util,sys
    from datetime import date
    spec=importlib.util.spec_from_file_location("viralgen_campaign_test",Path(__file__).parents[1]/"tools/produccion_programada.py")
    m=importlib.util.module_from_spec(spec); monkeypatch.setitem(sys.modules,spec.name,m);spec.loader.exec_module(m)
    campaign=m.Campaign(profile="infantil_cuentos",brief="Campana de ficcion sin intervencion editorial.",weekdays=[1],duration=50)
    day=date(2026,11,30)
    for k in ("OPENAI_API_KEY","OPENAI_MODEL","OPENAI_IMAGE_MODEL","ELEVENLABS_API_KEY","ELEVENLABS_MODEL_ID","ELEVENLABS_VOICE_ID"):
        monkeypatch.setenv(k,"test")
    called=[]
    def fail(*a,**kw):
        called.append(1);return SimpleNamespace(returncode=10,stdout="{}")
    monkeypatch.setattr(m.subprocess,"run",fail)
    with pytest.raises(ValueError,match="guion"): m.run(campaign,tmp_path,day,True)
    assert m.run(campaign,tmp_path,day,True)["record"]==("blocked","guion") and len(called)==1
