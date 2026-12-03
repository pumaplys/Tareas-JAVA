# Producción y entrega sin aprobación por episodio

El temporizador de publicación instalado con el piloto llama al trabajador; por sí solo no crea guiones ni autoriza planes. Esta revisión añade producción por campaña y recogida de renders según reglas de instalación. Una persona configura las cuentas y las reglas una vez. Los programas no declaran que alguien revisó, publicó o vio un episodio.

## Activación en la instalación de Nubaria

Desde un checkout de esta revisión: `bash viralgen/tools/activar_colector.sh` como root. Conserva el servicio y la base de datos y **no** repite el instalador del primer piloto. Instala el nuevo código en /opt/viralgen-automatico y un drop-in del worker que llama a `publish collect --policy /etc/viralgen/rutas.json --apply` antes de cada pasada. La muestra que crea solo encamina futuros trabajos infantiles a Nubaria (privado, audiencia infantil, IA declarada, sin notificar). La fecha de alta usa UTC; los trabajos históricos no se incorporan. Los archivos del siguiente episodio deben estar en /var/lib/viralgen; no se da acceso a /root. El colector no genera otro video para probar la instalación. Para desactivar solamente la recogida, retira el drop-in 60-colector.conf y ejecuta systemctl daemon-reload; las entregas ya autorizadas siguen su curso.

Si el instalador de `2bf014e` se detuvo en la vista previa con `Permission denied: '.env'`, ejecuta **desde un checkout que contenga la corrección**: `bash viralgen/tools/activar_colector.sh --reanudar`. El proceso de prueba anterior heredaba el directorio privado del administrador. El corregido parte de /opt/viralgen-automatico; no necesita abrir /root ni copiar un .env. La reanudación comprueba el contenido instalado y la regla original (incluida su fecha), los conserva y se detiene si ya existen las unidades o la configuración no coincide. No habilita los temporizadores de producción.

Con la configuración del servicio cargada, `python -m viralgen publish collect --policy /etc/viralgen/rutas.json` evalúa sin enviar ni encolar. Usa SQLite para asegurar que coinciden las exportaciones, identifica la revisión del guion por hash y revalida el MP4. Si detecta varios renders finales al mismo tiempo para un trabajo, lo detiene. Una nueva revisión posterior de un trabajo enviado tampoco se envía de nuevo.

## Producción

Las unidades viralgen-produce@.service y .timer se instalan **sin activar consumo**. Por cada campaña, configura una vez (propietario root; .env 0600, JSON legible para el usuario viralgen):

- `/etc/viralgen/campana-nubaria.json`, por ejemplo `{"profile":"infantil_cuentos","brief":"Genera un cuento original de misterio cotidiano para Lumi. Una protagonista y siete escenas solo de imagen.","weekdays":[1],"duration":50}`. Los días ISO van de lunes (1) a domingo (7).
- `/etc/viralgen/produccion-nubaria.env`: OPENAI_API_KEY, OPENAI_MODEL, OPENAI_IMAGE_MODEL, ELEVENLABS_API_KEY, ELEVENLABS_MODEL_ID, ELEVENLABS_VOICE_ID (Luisa: ByzPpv6d6pT90CCpgb7k). Usa los modelos habilitados en tu cuenta. Fija los topes de llamadas, por ejemplo VIRALGEN_MAX_CALLS_PER_JOB=6, VIRALGEN_MAX_TRANSPORT_RETRIES=0, VIRALGEN_MEDIA_MAX_GENERATION_ATTEMPTS=12, VIRALGEN_MEDIA_MAX_SAFE_RETRIES=0, VIRALGEN_VOICE_MAX_REQUESTS_PER_JOB=10. Son topes de solicitudes, no de dólares. No guardes claves en el repositorio. La música depende de los recursos de voz/sonido configurados; no se reaprovecha automáticamente la mezcla de otro cuento.
- Rarezas usa los ficheros homólogos con sufijo rarezas, profile `curiosidades_corto` y un `source_pack` real, legible para el servicio y con hechos revisados; no se usa el catálogo de prueba.
- Tras configurar la cadencia y presupuesto, habilita la campaña: `systemctl enable --now viralgen-produce@nubaria.timer` o `viralgen-produce@rarezas.timer`. Los días configurados, el productor ejecuta guion → voz → medios → montaje. No pide confirmación por vídeo. Si un control no pasa o una etapa se interrumpe, registra ese episodio y no vuelve a comprarlo con la siguiente activación. No hay recuperación automática de trabajos históricos. La siguiente fecha genera una identidad diferente. Los límites de los proveedores siguen aplicándose.

## Rarezas: transporte delegado en Buffer (Instagram profesional y TikTok)

Es una alternativa al transporte nativo de Meta y a TikTok manual; no cambia los bloqueos de esos adaptadores. No uses dos transportes simultáneos para la misma cuenta. No se invoca Direct Post de TikTok con una app privada propia.

1. Vincula las cuentas @rarezasalminuto a Buffer: Instagram profesional y TikTok. Crea una API key de Buffer. Tras cargarla como BUFFER_API_KEY en la terminal privada de la VPS, `PYTHONPATH=/opt/viralgen-automatico/src /opt/viralgen-repo/viralgen/.venv/bin/python /opt/viralgen-automatico/tools/buffer_cuentas.py` lista organizaciones y cuentas (solo consultas). Verifica service, name, id (ID de Buffer) y serviceId (ID de la red).
2. Configura `/etc/viralgen/buffer.env` (root, 0600): BUFFER_API_KEY, BUFFER_ORGANIZATION_ID, VIRALGEN_BUFFER_BUCKET, AWS_REGION y credenciales AWS con acceso a PutObject/GetObject sobre el prefijo viralgen-buffer/. Usa un bucket S3 privado, sin ACL públicas, con caducidad automática de objetos del prefijo (por ejemplo 1 día). Buffer necesita una URL alcanzable hasta que publique; el adaptador usa shareNow y un GET firmado de dos horas. No registra la URL ni el token. La cuenta o política del bucket puede reducir la vida útil; hay que verificarlo en la instalación real. No se contrata ni crea un bucket por instalar Viralgen.
3. Se puede ejecutar como root, con la configuración de Buffer y AWS cargada, `PYTHONPATH=/opt/viralgen-automatico/src /opt/viralgen-repo/viralgen/.venv/bin/python /opt/viralgen-automatico/tools/conectar_rarezas.py`. Primero consulta y muestra el resultado sin escribir; con `--apply` guarda ambas rutas a la vez, solamente para trabajos creados desde ese momento. Internamente añade dos entradas a `routes` en /etc/viralgen/rutas.json: una por red, con `transport:"buffer"`, `profile:"curiosidades_corto"`, `channel:"curiosidades"`, `platform:"tiktok"` o `"instagram_reels"`, `alias:"rarezas_tk"` o `"rarezas_ig"`, `account_id` igual a serviceId, `buffer_channel` igual a id, `handle:"rarezasalminuto"`, `visibility:"public"`, `audience:"not_made_for_kids"`, `disclosure:"contains_realistic_synthetic_media"`. Esto habilita entregas reales para las cuentas indicadas. El modo de esta ruta es publicación automática, nunca recordatorio móvil. Verifica primero la identidad con la consulta anterior. El recibo de Buffer no certifica la visibilidad efectiva si la red no la devuelve.
4. Por cada entrega, comprueba de nuevo la cuenta y sus capacidades, revalida el paquete y reserva la identidad antes de enviar bytes. Si se pierde la respuesta de creación, el estado conserva la incertidumbre; no abre otra publicación. Un ID de Buffer no es una entrega en la red. Solo se marca entregado si Buffer devuelve sent, automatic, el canal correcto y el enlace externo de la red. La tabla buffer_outbox guarda la intención, actor, estado, ID del proveedor y enlace, separados de los recibos de la API de YouTube.
5. Diagnóstico local sin claves: `python -m viralgen publish automatic-status`. Nada llama a Buffer hasta activar rutas para cuentas concretas y disponer de un trabajo, o consultar el inventario expresamente. El proyecto no ha probado estos canales contra cuentas reales todavía.

Fuentes: [API de Buffer](https://developers.buffer.com/guides/getting-started.html), [programación y capacidades](https://developers.buffer.com/guides/posts-and-scheduling.html), [medios HTTPS](https://developers.buffer.com/guides/hosting-media.html), [metadatos TikTok](https://developers.buffer.com/types/TikTokPostMetadataInput.html), [metadatos de Instagram](https://developers.buffer.com/types/InstagramPostMetadataInput.html), [directrices de TikTok](https://developers.tiktok.com/doc/content-sharing-guidelines/).

### Rarezas con Cloudinary, sin AWS

El colector instalado lee `/etc/viralgen/buffer.env`. Con
`VIRALGEN_BUFFER_HOSTING=cloudinary` utiliza CLOUDINARY_CLOUD_NAME,
CLOUDINARY_API_KEY y CLOUDINARY_API_SECRET. La configuración de S3 sigue
funcionando como antes si no se elige otro alojamiento.

Desde el checkout fijado, con la clave piloto de Buffer ya guardada, ejecutar
en una terminal SSH como root:
`PYTHONPATH="$PWD/src" /opt/viralgen-repo/viralgen/.venv/bin/python tools/activar_cloudinary_rarezas.py`.
El instalador lee las credenciales de forma privada, coteja organización,
cuentas e IDs, y usa un MP4 sintético de un segundo para verificar subida
firmada, descarga pública íntegra y borrado. No llama a createPost. Tras
verificar instala solo los módulos esperados y habilita las dos rutas para
trabajos futuros de curiosidades. No crea un productor ni un paquete de hechos.

Los MP4 de producción tienen una URL pública estable y el SHA-256 en el
identificador. No se sobrescriben ni caducan mientras Buffer pueda necesitarlos.
La limpieza de estos MP4 es manual tras comprobar ambas entregas; borrar
antes puede romper publicaciones pendientes. El límite local es de 100 MB por MP4.
Fuentes: https://cloudinary.com/documentation/upload_images y
https://developers.buffer.com/guides/hosting-media.html.
