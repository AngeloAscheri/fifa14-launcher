#!/usr/bin/env bash
# Lo llama Lutris antes de abrir FIFA 14 ("script antes de lanzar", esperando a que termine).
# Muestra el launcher (buscar / actualizar) y termina SIEMPRE con 0: el juego abre pase lo que pase.
B="${FIFA14H_BASE:-$HOME/.local/share/fifa14-historicos}"
L="$B/bin/fifa14-launcher"
[ -f "$B/launcher.log" ] && [ "$(stat -c %s "$B/launcher.log")" -gt 1048576 ] && mv -f "$B/launcher.log" "$B/launcher.log.1"
if [ -e "$B/saltear-una-vez" ]; then rm -f "$B/saltear-una-vez"      # recién instalado con la ventana del launcher (abrir.sh)
elif [ -x "$L" ] && [ ! -e "$B/sin-launcher" ]; then
  echo "=== $(date '+%F %T')" >> "$B/launcher.log"
  "$L" -- python3 "$B/bin/motor.py" >> "$B/launcher.log" 2>&1
fi
# 7 mandos y arreglo del público (docs/mandos.md): queda de fondo hasta que Lutris abre el juego. $B/sin-siete-mandos apaga solo los mandos
[ -f "$B/bin/mandos.py" ] && setsid -f python3 "$B/bin/mandos.py" </dev/null >/dev/null 2>&1
# modo juego de Steam: apaga la capa de gamescope solo para este juego (si no, se cierra al arrancar)
[ -f "$B/bin/modo_juego.py" ] && python3 "$B/bin/modo_juego.py" poner </dev/null >> "$B/launcher.log" 2>&1
exit 0
