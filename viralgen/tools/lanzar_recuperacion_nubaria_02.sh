#!/usr/bin/env bash
# Se ejecuta como root desde un git archive fijado; el trabajo corre como viralgen.
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
tools=$(cd "$(dirname "$0")" && pwd)
base=/opt/viralgen-automatico
data=/var/lib/viralgen
py=/opt/viralgen-repo/viralgen/.venv/bin/python
test -x "$py"
test -f /etc/viralgen/produccion-nubaria.env
systemctl is-active --quiet viralgen-publish-worker.timer
# Los dos scripts deben seguir accesibles una vez que cierre SSH. No contienen claves.
r=$(mktemp -d /run/viralgen-caja.XXXXXXXX)
install -m0644 "$tools"/{produccion_programada,reanudar_nubaria_02}.py "$r/"
chmod 0755 "$r"
args=(--collect --service-type=exec --uid=viralgen --gid=viralgen
      --working-directory="$base" --property=ProtectHome=true --property=ProtectSystem=strict
      --property=PrivateTmp=true --property=NoNewPrivileges=true --property=UMask=0077
      --property=ReadWritePaths="$data" --property=RuntimeMaxSec=2h
      --setenv="PYTHONDONTWRITEBYTECODE=1" --setenv="PYTHONPATH=$base/src"
      --setenv="VIRALGEN_DATA_DIR=$data" --setenv="VIRALGEN_PROFILES_PATH=$base/examples/perfiles_solo_imagenes.json")
cmd=(/usr/bin/flock -w 30 "$data/produccion.lock" "$py" "$r/reanudar_nubaria_02.py")
preview=$(systemd-run --quiet --pipe --wait "${args[@]}" -p PrivateNetwork=true -- "${cmd[@]}")
echo "$preview"
if ! python3 -c 'import json,sys; sys.exit(json.load(sys.stdin).get("state")!="revision_admisible")' <<< "$preview"; then
  echo "No se inicia otra ejecucion."; exit 0
fi
systemd-run --unit=viralgen-recuperar-nubaria-02 "${args[@]}" \
    -p EnvironmentFile=/etc/viralgen/produccion-nubaria.env -- "${cmd[@]}" --apply
echo "RECUPERACION_INICIADA: consulta el servicio viralgen-recuperar-nubaria-02 y el recibo de YouTube."
