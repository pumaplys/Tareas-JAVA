#!/usr/bin/env bash
# Staging de un único archivo editorial conocido; nunca se da acceso a /root.
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
app=$(cd "$(dirname "$0")/.." && pwd)
base=/opt/viralgen-automatico
data=/var/lib/viralgen
py=/opt/viralgen-repo/viralgen/.venv/bin/python
src=/root/viralgen-datos/jobs/bb3a5a11-8c8e-43aa-baf7-fe5e21a7604a/media/04a2f961-d2e5-4691-b6c1-7b092b774957/references/lumi.jpg
systemctl is-active --quiet viralgen-publish-worker.timer
[[ -f $src && $(realpath -e -- "$src") == "$src" ]] || { echo FALTA_REFERENCIA_ORIGINAL; exit 1; }
r=$(mktemp -d /run/viralgen-cache.XXXXXXXX)
trap 'rm -rf -- "$r"' EXIT
cp -R "$app/src" "$r/src"
chmod -R a+rX "$r/src"
install -m 0644 "$app/tools"/{cache_nubaria_02,produccion_programada}.py "$r/"
install -m 0440 -o root -g viralgen "$src" "$r/lumi.jpg"
chgrp viralgen "$r"; chmod 0750 "$r"
args=(--collect --service-type=exec --uid=viralgen --gid=viralgen --working-directory="$base"
      -p ProtectHome=true -p ProtectSystem=strict -p PrivateTmp=true -p NoNewPrivileges=true
      -p UMask=0077 -p "ReadWritePaths=$data" -p RuntimeMaxSec=2h
      -p EnvironmentFile=/etc/viralgen/produccion-nubaria.env
      --setenv=PYTHONDONTWRITEBYTECODE=1 --setenv="PYTHONPATH=$r/src"
      --setenv="VIRALGEN_DATA_DIR=$data" --setenv="VIRALGEN_PROFILES_PATH=$base/examples/perfiles_solo_imagenes.json")
cmd=(/usr/bin/flock -w 30 "$data/produccion.lock" "$py" "$r/cache_nubaria_02.py")
salida=$(systemd-run --quiet --pipe --wait "${args[@]}" -p PrivateNetwork=true -- "${cmd[@]}" preparar)
echo "$salida"
if python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["estado"]!="CACHE_LUMI_VERIFICADA")' <<<"$salida"; then
  systemd-run --unit=viralgen-nubaria-02-cache-medios "${args[@]}" -- "${cmd[@]}" medios
  trap - EXIT  # el servicio necesita su código después de terminar SSH; /run es temporal
  echo MEDIOS_REANUDADOS
fi
