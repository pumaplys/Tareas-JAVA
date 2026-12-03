Campaña pública de @rarezasalminuto. Produce tres vídeos de unos 35 s, cada uno con narración, imágenes y una base instrumental sintetizada localmente. Los catálogos incluyen una referencia de NASA Science y un extracto por afirmación. No se descargan imágenes ni grabaciones de la fuente. Las ilustraciones se generan para la campaña.

En la VPS, desde la raíz de un checkout fijado del subproyecto viralgen, ejecutar como root:
```bash
PYTHONPATH="$PWD/src" /opt/viralgen-repo/viralgen/.venv/bin/python campaigns/rarezas_01/instalar.py
```
El instalador lee solamente las dos claves y los cuatro identificadores de producción necesarios del archivo privado de Nubaria. La configuración privada resultante es propiedad de root (0600). Comprueba la política y el trabajador, instala únicamente una configuración específica para la instancia rarezas y activa la producción real. El archivo de credenciales de Buffer sigue perteneciendo al colector.

La configuración tiene tres fechas fijas (alta, +7 y +14 días en Madrid) y tres claves estables. El temporizador diario comprueba si corresponde una producción. El primer episodio se solicita al instalar; después de los tres no hay más compras. Cada episodio consume como máximo seis llamadas al generador de guiones, ocho solicitudes de voz y diez intentos de medios, sin reintentos de transporte configurados. Estos topes no expresan euros ni dólares. La música no llama a un proveedor.

La producción bloqueada, el resultado incierto o el recibo de una sola plataforma impiden gastar en el siguiente episodio. No se vuelve a crear el trabajo anterior. Una fecha de producción perdida no genera una ráfaga de vídeos atrasados. El envío parte del colector existente. El marcador de instalación no demuestra entrega. Comprobar la etapa y los enlaces (sin red, sin credenciales):
```bash
python3 /etc/viralgen/rarezas-v1/campana.py --estado
```
Solo se cuentan recibos reales del trabajo, cuenta y canal previstos. Las pruebas locales con proveedores simulados no sustituyen esos recibos. Para suspender futuras producciones: `systemctl disable --now viralgen-produce@rarezas.timer`. Esto no retira publicaciones ni cancela trabajos ya iniciados.
