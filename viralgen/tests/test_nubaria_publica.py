import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import pytest
from viralgen.publish.autocollect import check_nubaria_sound,NUBARIA_MUSIC_SHA
from viralgen.diskutil import sha256_file

ROOT=Path(__file__).resolve().parents[1]
def test_date_and_unrelated_routes(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"campaigns/nubaria_publica"))
    from activar import transition,ID
    r=dict(profile="infantil_cuentos",channel="infantil",platform="youtube_shorts",alias="nubaria",
           visibility="private",audience="made_for_kids",account_id=ID,disclosure="contains_realistic_synthetic_media")
    other=dict(r,profile="otro",alias="otro",account_id="otro")
    now=datetime(2026,12,4,0,0,tzinfo=timezone.utc)
    raw=json.dumps(dict(routes=[other,r],new_jobs_since="2026-11-29T00:00:00Z"))
    updated=transition(raw,now)
    a,b=json.loads(updated)["routes"]
    assert a==other and b==dict(r,visibility="public",since="2026-12-04T00:00:01Z")
    assert transition(updated,now) is None

@pytest.mark.parametrize("hashes, valid", [([],False),(["old"],False),([NUBARIA_MUSIC_SHA],True),([NUBARIA_MUSIC_SHA,"old"],False)])
def test_music_actually_in_render(tmp_path,hashes,valid):
    m=tmp_path/"render.json"; m.write_text(json.dumps({"audio":{"cues_used":[dict(cue_type="music",sha256=h) for h in hashes]}}))
    rule=SimpleNamespace(profile="infantil_cuentos",platform=SimpleNamespace(value="youtube_shorts"),visibility=SimpleNamespace(value="public"))
    if valid: check_nubaria_sound(rule,m)
    else:
        with pytest.raises(ValueError): check_nubaria_sound(rule,m)

def test_reproduce_public_master(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"campaigns/nubaria_publica"))
    from pasitos import compose
    p=tmp_path/"pasitos.wav"; compose(p)
    assert sha256_file(p)==NUBARIA_MUSIC_SHA
