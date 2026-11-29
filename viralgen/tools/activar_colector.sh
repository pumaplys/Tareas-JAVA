#!/usr/bin/env bash
# Ejecutar desde la copia de la revision nueva, no desde una descarga suelta.
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
raiz=$(cd "$(dirname "$0")/.." && pwd)
dest=/opt/viralgen-automatico
conf=/etc/viralgen
drop=/etc/systemd/system/viralgen-publish-worker.service.d
py=/opt/viralgen-repo/viralgen/.venv/bin/python
systemctl is-active --quiet viralgen-publish-worker.timer
for f in "$dest" "$conf/rutas.json" "$drop/60-colector.conf"; do
  if [[ -e $f || -L $f ]]; then echo "Configuracion existente: $f. No se sobrescribe."; exit 2; fi
done
cmp "$raiz/requirements.lock.txt" /opt/viralgen-repo/viralgen/requirements.lock.txt
install -d -m0755 "$dest" "$drop"
for p in src tools examples; do cp -R "$raiz/$p" "$dest/"; done
chmod -R a+rX "$dest"
# Codigo visible; configuracion controlada por root. No se copian credenciales.
inicio=$(date -u +%Y-%m-%dT%H:%M:%SZ)
cat > "$conf/rutas.json" <<JSON
{"new_jobs_since":"$inicio","routes":[{"profile":"infantil_cuentos","channel":"infantil","platform":"youtube_shorts","alias":"nubaria","account_id":"UCv_-kcUqN4wHOnBOzHHkTHA","visibility":"private","audience":"made_for_kids","disclosure":"contains_realistic_synthetic_media"}]}
JSON
chown root:viralgen "$conf/rutas.json"; chmod 0640 "$conf/rutas.json"
runuser -u viralgen -- env PYTHONPATH="$dest/src" VIRALGEN_DATA_DIR=/var/lib/viralgen VIRALGEN_PUBLISH_ACCOUNTS_PATH="$conf/cuentas.json" "$py" -m viralgen publish collect --policy "$conf/rutas.json"
cat > "$drop/60-colector.conf" <<UNIT
[Service]
WorkingDirectory=$dest
Environment=PYTHONPATH=$dest/src
EnvironmentFile=-$conf/buffer.env
ExecStartPre=-$py -m viralgen publish collect --policy $conf/rutas.json --apply
UNIT
install -m0644 "$raiz"/deploy/systemd/viralgen-produce@.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl is-active --quiet viralgen-publish-worker.timer
echo COLECTOR_PREPARADO
