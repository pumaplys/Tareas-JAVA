import hashlib
from pathlib import Path
from types import SimpleNamespace
import httpx2
import pytest

from viralgen.publish import cloudinary_stage as cl, buffer_route as route


@pytest.fixture
def conf(monkeypatch):
    for k,v in zip(cl.NAMES,("mycloud","123456","abcdef012345")):
        monkeypatch.setenv(k,v)
    monkeypatch.setenv("VIRALGEN_BUFFER_HOSTING","cloudinary")


@pytest.mark.parametrize("kind",["ok","foreign","html","wrong","denied"])
def test_signed_upload_public_identity(tmp_path,conf,monkeypatch,kind):
    monkeypatch.setattr(cl.time,"time",lambda:1234)
    p=tmp_path/"a.mp4"; p.write_bytes(b"the video")
    h=cl.sha256_file(p); pid="viralgen-rarezas/"+h
    url="https://res.cloudinary.com/mycloud/video/upload/v8/"+pid+".mp4"
    methods=[]
    def handler(req):
        methods.append(req.method)
        if req.method=="POST":
            assert str(req.url)=="https://api.cloudinary.com/v1_1/mycloud/video/upload"
            data=req.read()
            signature=hashlib.sha256(("overwrite=false&public_id="+pid+"&timestamp=1234abcdef012345").encode()).hexdigest()
            assert signature.encode() in data and p.read_bytes() in data and b"abcdef012345" not in data
            return httpx2.Response(403 if kind=="denied" else 200,json=dict(
                public_id=pid,version=8,secure_url=url if kind!="foreign" else "https://evil.invalid/foo"))
        assert str(req.url)==url and "authorization" not in req.headers
        return httpx2.Response(200,headers={"content-type":"text/html" if kind=="html" else "video/mp4"},
                               content=b"bad" if kind=="wrong" else p.read_bytes())
    monkeypatch.setattr(cl,"client",lambda:httpx2.Client(transport=httpx2.MockTransport(handler)))
    if kind=="ok": assert route.stage(p,h)==url
    else:
        with pytest.raises(ValueError): route.stage(p,h)
    assert methods==(["POST"] if kind in {"denied","foreign"} else ["POST","GET"])


def test_refuse_mutated_input_and_destroy_production(tmp_path,conf):
    p=tmp_path/"a"; p.write_bytes(b"mismatch")
    with pytest.raises(ValueError): cl.upload(None,p,"0"*64,"viralgen-rarezas/test")
    with pytest.raises(ValueError): cl.remove_probe(None,"viralgen-rarezas/"+("f"*64))


def test_setup_activates_both_only_after_smoke(tmp_path,conf,monkeypatch):
    import os
    monkeypatch.syspath_prepend(str(Path("tools").resolve()))
    import activar_cloudinary_rarezas as a
    monkeypatch.setattr(a,"CONF",tmp_path); monkeypatch.setattr(a,"APP",tmp_path/"app")
    monkeypatch.setattr(a,"PREVIOUS",{});monkeypatch.setattr(os,"geteuid",lambda:0)
    monkeypatch.setattr(a.sys,"stdin",SimpleNamespace(isatty=lambda:True))
    keys={"BUFFER_API_KEY":"buf","BUFFER_ORGANIZATION_ID":a.ORG}
    monkeypatch.setattr(a,"private_env",lambda p,n:keys if p.name=="buffer-piloto.env" else
                        dict(line.split("=",1) for line in p.read_text().splitlines()))
    monkeypatch.setattr("builtins.input",lambda _:"mycloud")
    answers=iter(["123456","abcdef012345","123456","abcdef012345"])
    monkeypatch.setattr(a.getpass,"getpass",lambda _:next(answers))
    active=[]
    def setup(policy,apply,expected):
        assert expected==a.EXPECTED
        if apply: active.append(True)
        return {"rutas_nuevas":[] if active else ["instagram_reels","tiktok"]}
    monkeypatch.setattr(a,"setup",setup)
    monkeypatch.setattr(a,"test_clip",lambda: (_ for _ in ()).throw(ValueError("fallo")))
    old=os.umask(0o077)
    try:
        with pytest.raises(ValueError,match="fallo"): a.run()
        assert not active and not (tmp_path/"buffer.env").exists()
        monkeypatch.setattr(a,"test_clip",lambda:None)
        a.run(); a.run()
        assert active==[True] and (tmp_path/"buffer.env").stat().st_mode & 0o777==0o600
    finally:
        os.umask(old)
