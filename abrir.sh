#!/usr/bin/env bash
# Acceso "FIFA 14 Históricos" (menú y escritorio). La primera vez muestra el launcher, que baja e instala el parche, y lo deja puesto en
# Lutris; después abre el juego por Lutris, como siempre. Lo que pasa queda en launcher.log e instalar.log.
B="${FIFA14H_BASE:-$HOME/.local/share/fifa14-historicos}"
exec >> "$B/instalar.log" 2>&1
echo "=== $(date '+%F %T')"
exec 9> "$B/.abrir"; flock -n 9 || exit 0           # doble clic repetido: uno solo
aviso() { echo "$1"; for v in "kdialog --title FIFA14 --error" "zenity --error --title FIFA14 --text" "notify-send FIFA14"; do command -v "${v%% *}" >/dev/null && { $v "$1"; return; }; done; }
if [ ! -s "$B/instalada" ]; then
  "$B/bin/fifa14-launcher" -- python3 "$B/bin/motor.py" >> "$B/launcher.log" 2>&1 9>&-
  [ -s "$B/instalada" ] || exit 1                    # el launcher ya mostró por qué no se pudo
  touch "$B/saltear-una-vez"                         # recién instalado: que no vuelva a aparecer antes del juego
fi
python3 "$B/bin/motor.py" lutris poner || { aviso "No se pudo poner el launcher en Lutris. Mirá $B/instalar.log"; exit 1; }
URL="$(python3 "$B/bin/motor.py" lanzable | head -1)"
[ -n "$URL" ] || { aviso "FIFA 14 no está en Lutris."; exit 1; }
# Modo juego de Steam: la capa Vulkan de gamescope cierra el juego con el DXVK de FIFA 14 (assert de vkroots). Vale solo para lo que se abre acá.
export DISABLE_GAMESCOPE_WSI=1; unset ENABLE_GAMESCOPE_WSI
if command -v lutris >/dev/null; then exec lutris "$URL" 9>&-; else exec flatpak run --env=DISABLE_GAMESCOPE_WSI=1 --unset-env=ENABLE_GAMESCOPE_WSI net.lutris.Lutris "$URL" 9>&-; fi
