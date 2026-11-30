"""Recomposición editorial local: mantiene el guion y los WAV del proveedor.

La pausa planificada se conserva en el guion. La copia de montaje añade tiempos
de observación explícitos, medidos en muestras y registrados en ritmo.json.
"""
from pathlib import Path
import shutil

from ..diskutil import atomic_write_json, sha256_file
from ..storage import Storage
from ..textutil import sha256_json
from .admission import check_voice_admission

from .pipeline import VoiceJobRequest, VoicePipeline
from .providers.base import VoiceProvider
from .schemas import VoiceManifest, IssueSeverity
from .storage import VoiceStorage


def require(ok, why):
    if not ok:
        raise ValueError(why)


class SoloClips(VoiceProvider):
    def __init__(self, source):
        self.name, self.model_id = source.provider.name, source.provider.model_id

    def synthesize(self, request, budget):
        raise ValueError("Clip sin identidad válida: síntesis prohibida en una edición local.")


class Edicion(VoicePipeline):
    def _fingerprint(self, *args):
        return sha256_json([super()._fingerprint(*args), self.proof])

    def _pause_samples(self, scene):
        return super()._pause_samples(scene) + self.extra[scene.scene_id]

    def _generate(self, document, profile, voice_profile, provider, voice_id, script_sha):
        src, dst = self.parent_dir, self._run_dir()
        clips = self.voice_storage.load_clips(self.parent.voice_run_id)
        require(dst != src and set(clips) == set(self.extra), "Clips de origen incompletos.")
        for scene in self.parent.scenes:
            row = clips[scene.scene_id]
            rel = f"audio/scenes/{scene.scene_id}.wav"
            require(row["clip_path"] == rel == scene.clip_path and
                    sha256_file(src/rel) == row["clip_sha256"] == scene.clip_sha256 and
                    row["clip_samples"] == scene.clip_samples, "Clip distinto al registrado.")
            (dst/rel).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(src/rel,dst/rel)
            self.voice_storage.save_clip(self.voice_run_id,row)
        atomic_write_json(dst/"ritmo.json",self.proof)
        self._issue("ritmo_editorial", "Pausas de montaje: ritmo.json, SHA-256 "+sha256_file(dst/"ritmo.json"),
                    IssueSeverity.INFO, blocking=False)
        return super()._generate(document,profile,voice_profile,provider,voice_id,script_sha)


def edit(settings, script, parent_path, extra_ms, key):
    script, parent_path = Path(script), Path(parent_path)
    src = VoiceManifest.model_validate_json(parent_path.read_bytes())
    base = settings.effective_data_dir(simulation=src.simulation)
    folder = base/"jobs"/src.job_id
    require(parent_path.resolve() == (folder/"voice"/src.voice_run_id/"voice.json").resolve()
            and script.resolve().parent == folder.resolve(), "Rutas ajenas al trabajo.")
    report = check_voice_admission(script_path=script, manifest_path=parent_path,settings=settings)
    allowed={"voz_lista","sin_bloqueos","palabras_cubren_la_narracion","duracion_en_tolerancia"}
    if src.simulation:
        allowed.update({"voz_real","guion_real"})
    require(report.contract_valid and {k for k,v in report.checks.items() if not v} <= allowed
            and {i.code for i in src.control.issues if i.blocking} == {"duracion_fuera_de_tolerancia"},
            "El origen tiene problemas distintos de la duración.")
    require(sha256_file(script)==src.source.source_script_sha256 and
            {s.scene_id for s in src.scenes}==set(extra_ms) and
            all(type(v) is int and 0<=v<=800 for v in extra_ms.values()) and
            extra_ms[max(src.scenes,key=lambda s:s.order).scene_id]==0, "Plan de pausas no válido.")
    rate=src.master.sample_rate_hz
    extra={k:round(v*rate/1000) for k,v in extra_ms.items()}
    require(all(s.pause_samples+extra[s.scene_id]<=1.5*rate for s in src.scenes), "Pausa demasiado larga.")
    proof=dict(version=1, parent_id=src.voice_run_id, parent_manifest_sha256=sha256_file(parent_path),
               parent_master_sha256=src.master.sha256,script_sha256=src.source.source_script_sha256,
               sample_rate_hz=rate, extra_samples=extra)
    with Storage(base) as db:
        vs=VoiceStorage(db)
        require(vs.load_manifest(src.voice_run_id)==src.model_dump(mode="json"), "Manifiesto no coincide con SQLite.")
        require(vs.get_run_by_key(key) is None or vs.get_run_by_key(key)["voice_run_id"] != src.voice_run_id,
                "Se necesita una identidad nueva.")
        count=vs.requests_used(src.job_id)
    runner=Edicion(settings,VoiceJobRequest(script,key,src.simulation),provider=SoloClips(src))
    runner.parent,runner.parent_dir,runner.extra,runner.proof=src,parent_path.parent,extra,proof
    outcome=runner.run()
    require(outcome.manifest_path and outcome.exit_code==0 and outcome.requests_new==0, "La recomposición no quedó lista.")
    dest=Path(outcome.manifest_path)
    revised=VoiceManifest.model_validate_json(dest.read_bytes())
    audit=check_voice_admission(script_path=script,manifest_path=dest,settings=settings)
    require(audit.admissible_for_preview if src.simulation else audit.admissible_for_assembly,"Falló la admisión del nuevo maestro.")
    require(revised.master.sample_count==src.master.sample_count+sum(extra.values())
            and revised.usage.requests_this_run==0 and revised.usage.characters_sent_this_run==0
            and revised.usage.requests_total==count and
            {s.scene_id:s.clip_sha256 for s in src.scenes}=={s.scene_id:s.clip_sha256 for s in revised.scenes}
            and sha256_file(parent_path)==proof["parent_manifest_sha256"]
            and sha256_file(parent_path.parent/src.master.path)==proof["parent_master_sha256"],
            "No se conservó el audio o el consumo del origen.")
    offsets={s.scene_id:s.start_s for s in revised.scenes}
    for s in src.scenes:
        offsets[s.scene_id]-=s.start_s
    require(len(src.words)==len(revised.words) and all(
        (a.scene_id,a.text,a.word_index)==(b.scene_id,b.text,b.word_index)
        and abs(b.start_s-a.start_s-offsets[a.scene_id])<0.00001
        and abs(b.end_s-a.end_s-offsets[a.scene_id])<0.00001
        for a,b in zip(src.words,revised.words)), "La alineación no se conservó.")
    return dest
