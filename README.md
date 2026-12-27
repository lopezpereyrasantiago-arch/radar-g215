# Radar y Memoria de Licitaciones de Obra · G215 S.A.

Versión pública (sin cuenta) de los tableros del proyecto "Radar de Licitaciones".

- `radar/` y `memoria/`: los tableros. Se publican con GitHub Pages.
- `data/memoria.json`: base histórica de la Memoria. La reemplaza la tarea diaria.
- `assets/g215.js`: conecta los tableros con Firestore (marcas en vivo y registro).
- `firestore.rules`: reglas de la base (copia de las publicadas en Firebase).
- Rama `registro`: copia automática del registro de marcas cada 15 minutos (`registro.csv`).

## Actualización diaria

La tarea programada del Radar, después de publicar los artefactos en Claude, corre:

```
python3 scripts/publicar.py --radar <html del Radar> --memoria-html <html de la Memoria> --memoria-dir <export de la Memoria>
git add -A && git commit -m "Datos <fecha>" && git push
```

Si cambia el código de los tableros en Claude, `publicar.py` lo detecta y regenera la versión pública con `scripts/armar_radar.py` y `scripts/armar_memoria.py`. Si un cambio rompe esa adaptación, mantiene la versión anterior con los datos nuevos y lo avisa.

## Mails conseguidos por teléfono (artefacto Llamadas G215)

`scripts/importar_llamadas.py` pasa al directorio de empresas (`claude/empresas-contacto-g215.csv` del proyecto) los mails que se consiguieron llamando y las empresas marcadas "Descartar". La tarea lo corre al arranque, antes de armar la base de los hilos, para que H8 no vuelva a buscar esas empresas. La base del artefacto no se puede leer desde Python: la tarea la baja con `db_list` (colección `llamadas`) y `read_file` (`empresas.json`) y le pasa los dos archivos al script. Detalle de reglas en el docstring del script.
