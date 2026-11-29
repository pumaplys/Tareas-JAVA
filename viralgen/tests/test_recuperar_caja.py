"""Borrador de siete escenas: revisión local y despacho posterior simulado."""
import json
import sqlite3
from pathlib import Path

from test_revision import _construir_original, JOB_ID
from viralgen import revision
from viralgen.assembly import apply_validation_result
from viralgen.schemas.document import ScriptDocument
from viralgen.profiles import get_profile
from viralgen.textutil import sha256_text
from viralgen.validation import validate_document

def test_recupera_misma_clave_desde_voz_una_sola_vez(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path("tools").resolve()))
    import reanudar_nubaria_02 as rec
    cfg, storage, path, doc = _construir_original(tmp_path)
    texts = [
        "¿Por qué no cierra? Lumi miró su caja: la tapa quedaba torcida sobre los pañuelos.",
        "Quería guardar todos sus pañuelos. En vez de empujar la tapa, decidió hacer una prueba.",
        "Sacó los pañuelos y puso la tapa sobre la caja vacía. Esta vez encajó perfectamente.",
        "Entonces observó la pila: era tan alta que los pañuelos sobresalían del borde de la caja.",
        "Lumi sonrió. Con paciencia, dobló cada pañuelo y pensó en otra forma de colocarlos.",
        "Los acomodó uno al lado del otro. Ahora todos cabían y la tapa cerró sin esfuerzo.", rec.ORIGINAL]
    for i,(s,t) in enumerate(zip(doc["scenes"],texts,strict=True),1):
        s.update(scene_id=f"s{i}", narration_text=t, pause_after_s=0.15,
                 beat=("hook","context","development","development","development","resolution","close")[i-1])
        s["captions"]["emphasis_words"] = {6:["cabían","cerró"],7:["paso a paso"]}.get(i,[])
    doc["idea"]["hook_variants"][0]["text"]="¿Por qué no cierra?"
    model=ScriptDocument.model_validate(doc)
    revision.recompute(model,target_wpm=125)
    report=validate_document(model,profile=get_profile("infantil_cuentos",cfg.profiles_path),promise=rec.PROMISE)
    assert [v.code for v in report.issues]==["cierre_sin_promesa"]
    apply_validation_result(model,warnings=report.warning_texts(),has_evidence_doubt=False)
    doc=model.model_dump(mode="json")
    storage.save_script(JOB_ID,doc,"needs_review")
    with storage.write() as db:
        db.execute("UPDATE jobs SET job_key=?,status='needs_review' WHERE job_id=?",(rec.KEY,JOB_ID))
        db.execute("UPDATE idea_candidates SET payload_json=json_set(payload_json,'$.promise',?) WHERE job_id=?",(rec.PROMISE,JOB_ID))
    path.write_text(json.dumps(doc))
    storage.record_export(JOB_ID,path=str(path),sha256=sha256_text(json.dumps(doc,ensure_ascii=False,sort_keys=True)),status="ok")
    storage.close()
    with sqlite3.connect(cfg.data_dir/"produccion-periodica.sqlite3") as l:
        l.execute("CREATE TABLE episodios(clave TEXT PRIMARY KEY,estado TEXT,etapa TEXT)")
        l.execute("INSERT INTO episodios VALUES(?,'blocked','guion')",(rec.KEY,))
    def mock_media(ledger,key,data,script):
        assert json.loads(Path(script).read_bytes())["scenes"][-1]["narration_text"]==rec.CLOSING
        assert Path(script)!=path and json.loads(path.read_bytes())==doc and key==rec.KEY
        return "simulado"
    monkeypatch.setattr(rec,"producir_medios",mock_media)
    assert rec.recuperar(cfg)["state"]=="revision_admisible"
    assert not list(path.parent.glob("script.revision-*"))
    assert rec.recuperar(cfg,True)["state"]=="ready"
    assert rec.recuperar(cfg,True)["state"]=="sin_reenvio"
