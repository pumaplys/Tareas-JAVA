#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
app=$(cd "$(dirname "$0")/.." && pwd)
base=/opt/viralgen-automatico
data=/var/lib/viralgen
py=/opt/viralgen-repo/viralgen/.venv/bin/python
systemctl is-active --quiet viralgen-publish-worker.timer
r=$(mktemp -d /run/viralgen-ritmo.XXXXXXXX)
cp -R "$app/src" "$r/src"
install -m0644 "$app/tools"/{ritmo_nubaria_02,produccion_programada}.py "$r/"
chmod -R a+rX "$r"
args=(--collect --service-type=exec --uid=viralgen --gid=viralgen --working-directory="$base"
      -p ProtectHome=true -p ProtectSystem=strict -p PrivateTmp=true -p NoNewPrivileges=true
      -p UMask=0077 -p "ReadWritePaths=$data" -p RuntimeMaxSec=2h
      -p EnvironmentFile=/etc/viralgen/produccion-nubaria.env
      --setenv=PYTHONDONTWRITEBYTECODE=1 --setenv="PYTHONPATH=$r/src"
      --setenv="VIRALGEN_DATA_DIR=$data" --setenv="VIRALGEN_PROFILES_PATH=$base/examples/perfiles_solo_imagenes.json")
cmd=(/usr/bin/flock -w 30 "$data/produccion.lock" "$py" "$r/ritmo_nubaria_02.py")
salida=$(systemd-run --quiet --pipe --wait "${args[@]}" -p PrivateNetwork=true -- "${cmd[@]}" editar) || { echo "$salida"; exit 1; }
echo "$salida"
if python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["estado"]!="VOZ_EDITADA_VERIFICADA")' <<<"$salida"; then
  systemd-run --unit=viralgen-nubaria-02-medios "${args[@]}" -- "${cmd[@]}" continuar
  echo MEDIOS_INICIADOS
fi
