from pathlib import Path
import runpy

import pytest


def lector():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] /
                              "tools/iniciar_nubaria.py"))["leer_clave"]


def test_diagnostica_y_reintenta_sin_imprimir_secreto(monkeypatch, capsys):
    ask = lector()
    secret = "sk-proj-ficticia-0123"
    inputs = ["", "sk-oculta…", "key_identificador", "token erroneo", "otro_id",
              '\x1b[200~ export OPENAI_API_KEY = "' + secret + '" \x1b[201~']
    responses = iter(inputs)
    monkeypatch.setattr("getpass.getpass", lambda _: next(responses))
    assert ask("OPENAI_API_KEY") == secret
    msgs = capsys.readouterr().err
    assert msgs.count("Vuelve a intentarlo") == 5
    assert all(raw not in msgs for raw in inputs[1:])
    assert secret not in msgs


def test_segunda_clave_no_reinicia_la_primera(monkeypatch):
    ask = lector()
    prompts = []
    responses = iter(["sk-ficticia", "mal pegada", " 'ficticia-eleven' "])
    def answer(prompt):
        prompts.append(prompt.split()[0])
        return next(responses)
    monkeypatch.setattr("getpass.getpass", answer)
    assert [ask(k) for k in ("OPENAI_API_KEY","ELEVENLABS_API_KEY")] == [
        "sk-ficticia", "ficticia-eleven"]
    assert prompts == ["OPENAI_API_KEY", "ELEVENLABS_API_KEY", "ELEVENLABS_API_KEY"]


@pytest.mark.parametrize("exc", [EOFError, KeyboardInterrupt])
def test_cancelar_no_vuelve_a_pedir(monkeypatch, exc):
    def cancelar(_):
        raise exc
    ask = lector()
    monkeypatch.setattr("getpass.getpass", cancelar)
    with pytest.raises(SystemExit, match="Sin cambios"):
        ask("OPENAI_API_KEY")
