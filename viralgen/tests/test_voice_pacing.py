import json
from pathlib import Path
import pytest
from viralgen.voice.providers.mock import MockVoiceProvider
from viralgen.voice.pacing import edit
from viralgen.voice.admission import check_voice_admission


def test_recompone_sin_resintesis_y_con_prueba_de_origen(voice_settings, script_path, run_voice):
    raw = json.loads(script_path.read_bytes())
    scenes = raw["scenes"]
    target = raw["video"]["target_duration_s"]
    hz = voice_settings.voice_sample_rate_hz
    speech = (target * .9 - 1 - sum(s["pause_after_s"] for s in scenes)) / len(scenes)
    class Breve(MockVoiceProvider):
        def _clip_samples(self, request):
            return round(speech * hz)
    o = run_voice(script_path, provider=Breve(settings=voice_settings), voice_key="origen")
    assert o.exit_code == 10
    source = Path(o.manifest_path)
    before = source.read_bytes()
    pauses = {s["scene_id"]: 350 for s in scenes}
    pauses[scenes[-1]["scene_id"]] = 0
    dest = edit(voice_settings, script_path, source, pauses, "edicion")
    assert dest != source and source.read_bytes() == before
    revised = json.loads(dest.read_bytes())
    assert revised["usage"]["requests_this_run"] == 0
    assert revised["usage"]["characters_sent_this_run"] == 0
    assert revised["master"]["sample_count"] == json.loads(before)["master"]["sample_count"] + sum(pauses.values()) * hz // 1000
    assert edit(voice_settings, script_path, source, pauses, "edicion") == dest
    def audit():
        return check_voice_admission(settings=voice_settings, script_path=script_path, manifest_path=dest)
    assert audit().admissible_for_preview and not audit().admissible_for_assembly
    with pytest.raises(ValueError):
        edit(voice_settings, script_path, source, {**pauses, scenes[-1]["scene_id"]: 100}, "cola")
    proof = dest.with_name("ritmo.json")
    proof.write_bytes(proof.read_bytes() + b" ")
    assert not audit().admissible_for_preview


def test_reserva_una_vez_la_continuacion(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import sqlite3
    monkeypatch.syspath_prepend(str(Path("tools").resolve()))
    import ritmo_nubaria_02 as r
    from viralgen.diskutil import sha256_file

    job, vid = "episodio", "original"
    folder = tmp_path / "jobs" / job
    original = folder / "voice" / vid / "voice.json"
    original.parent.mkdir(parents=True)
    original.write_text("{}")
    script = folder / "script.revision-1.json"
    script.write_text("{}")
    with sqlite3.connect(tmp_path/"produccion-periodica.sqlite3") as ledger:
        ledger.execute("CREATE TABLE episodios(clave TEXT PRIMARY KEY, estado TEXT, etapa TEXT)")
        ledger.execute("INSERT INTO episodios VALUES(?, 'blocked', 'voz')", (r.KEY,))
    with sqlite3.connect(tmp_path/"viralgen.sqlite3") as db:
        db.execute("CREATE TABLE jobs(job_id,job_key,profile_id,simulation)")
        db.execute("CREATE TABLE voice_runs(job_id,voice_run_id,script_path,voice_key,status,simulation)")
        db.execute("INSERT INTO jobs VALUES(?,?,'infantil_cuentos',0)", (job,r.KEY))
        db.executemany("INSERT INTO voice_runs VALUES(?,?,?,?,?,0)", [
            (job,vid,str(script),r.KEY,"needs_review"), (job,"edit",str(script),r.EDIT,"ready")])
    src = SimpleNamespace(job_id=job, voice_run_id=vid, simulation=False,
                          provider=SimpleNamespace(name="elevenlabs",voice_id="ByzPpv6d6pT90CCpgb7k"),
                          master=SimpleNamespace(actual_duration_s=42.277),
                          source=SimpleNamespace(source_script_sha256=sha256_file(script)),
                          usage=SimpleNamespace(requests_total=7))
    monkeypatch.setattr(r, "VoiceManifest", SimpleNamespace(model_validate_json=lambda _:src))
    monkeypatch.setattr(r,"check_voice_admission",lambda **kw:SimpleNamespace(admissible_for_assembly=True))
    calls = []
    def next_stage(ledger, key, data, s, v):
        calls.append((key, Path(s), Path(v)))
        return "montaje de prueba"
    monkeypatch.setattr(r,"producir_desde_voz",next_stage)
    settings = SimpleNamespace(data_dir=tmp_path)
    assert r.run(settings,"continuar")["estado"] == "ready"
    assert r.run(settings,"continuar")["estado"] == "SIN_REENVIO"
    assert calls == [(r.KEY, script, folder/"voice"/"edit"/"voice.json")]
