#!/usr/bin/env bash
# Ejecutar desde el archivo git de la revision, no desde una descarga suelta.
set -euo pipefail
umask 077
fallo() { echo "DETENIDO: $*" >&2; exit 2; }
[[ $EUID == 0 ]] || fallo "Ejecuta como root."
case "${1-}:$#" in :0) reanudar=0 ;; --reanudar:1) reanudar=1 ;; *) fallo "Uso: activar_colector.sh [--reanudar]" ;; esac
raiz=$(cd "$(dirname "$0")/.." && pwd)
dest=/opt/viralgen-automatico
conf=/etc/viralgen
drop=/etc/systemd/system/viralgen-publish-worker.service.d
units=/etc/systemd/system
py=/opt/viralgen-repo/viralgen/.venv/bin/python
politica=$conf/rutas.json
exec 9>/run/lock/viralgen-instalacion.lock
flock -n 9 || fallo "Hay otra instalacion en curso."
systemctl is-active --quiet viralgen-publish-worker.timer
cmp "$raiz/requirements.lock.txt" /opt/viralgen-repo/viralgen/requirements.lock.txt
for f in "$drop/60-colector.conf" "$units/viralgen-produce@.service" "$units/viralgen-produce@.timer"; do
  [[ ! -e $f && ! -L $f ]] || fallo "Ya existe $f. No se sobrescribe."
done
generar_politica() {
  printf '{"new_jobs_since":"%s","routes":[{"profile":"infantil_cuentos","channel":"infantil","platform":"youtube_shorts","alias":"nubaria","account_id":"UCv_-kcUqN4wHOnBOzHHkTHA","visibility":"private","audience":"made_for_kids","disclosure":"contains_realistic_synthetic_media"}]}\n' "$1"
}
if (( reanudar )); then
  [[ -d $dest && ! -L $dest && -f $politica && ! -L $politica ]] || fallo "No se reconoce la instalación parcial."
  [[ $(stat -c '%U:%G:%a' "$politica") == root:viralgen:640 ]] || fallo "Propietario o permisos de rutas.json inesperados."
  [[ $(find "$dest" \( ! -user root -o -perm /022 -o \( ! -type f ! -type d \) \) -print -quit) == "" ]] || fallo "Arbol instalado no fiable."
  [[ $(find "$dest" -mindepth 1 -maxdepth 1 ! -name src ! -name tools ! -name examples -print -quit) == "" ]] || fallo "Hay contenido inesperado en el directorio instalado."
  for p in src tools examples; do
    [[ -d $dest/$p ]] || fallo "Falta $dest/$p"
    if [[ $p == tools ]]; then
      diff -qr --exclude=activar_colector.sh "$raiz/tools" "$dest/tools" || fallo "Herramientas distintas."
      anterior=d80190b04dd2a832957bfc91f360c7b430ee3179b08924a19f62a5e13238868e
      cmp -s "$raiz/tools/activar_colector.sh" "$dest/tools/activar_colector.sh" || \
        [[ $(sha256sum "$dest/tools/activar_colector.sh" | cut -d' ' -f1) == "$anterior" ]] || fallo "Instalador anterior desconocido."
    else
      diff -qr "$raiz/$p" "$dest/$p" || fallo "Codigo instalado distinto."
    fi
  done
  inicio=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["new_jobs_since"])' "$politica" 2>/dev/null) || fallo "Politica anterior no reconocida."
  [[ $inicio =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] &&
    generar_politica "$inicio" | cmp -s - "$politica" || fallo "La politica no coincide con la del piloto."
else
  for f in "$dest" "$politica"; do
    [[ ! -e $f && ! -L $f ]] || fallo "Ya existe $f. Para el fallo previo a instalar unidades usa --reanudar."
  done
  install -d -m0755 "$dest" "$drop"
  for p in src tools examples; do cp -R "$raiz/$p" "$dest/"; done
  chmod -R a+rX "$dest"
  generar_politica "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$politica"
  chown root:viralgen "$politica"; chmod 0640 "$politica"
fi
# runuser conserva el cwd. Nunca resolver .env desde /root o el checkout temporal.
(
  cd "$dest"
  runuser -u viralgen -- env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$dest/src" VIRALGEN_DATA_DIR=/var/lib/viralgen VIRALGEN_PUBLISH_ACCOUNTS_PATH="$conf/cuentas.json" "$py" -m viralgen publish collect --policy "$politica"
)
install -d -m0755 "$drop"
cat > "$drop/60-colector.conf" <<UNIT
[Service]
WorkingDirectory=$dest
Environment=PYTHONPATH=$dest/src
EnvironmentFile=-$conf/buffer.env
ExecStartPre=-$py -m viralgen publish collect --policy $politica --apply
UNIT
install -m0644 "$raiz"/deploy/systemd/viralgen-produce@.{service,timer} "$units/"
systemctl daemon-reload
systemctl is-active --quiet viralgen-publish-worker.timer
echo COLECTOR_PREPARADO
