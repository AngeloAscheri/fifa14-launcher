#!/usr/bin/env bash
# Pone el launcher de FIFA 14 Históricos en esta PC (una vez; después se actualiza solo). Lo llaman instalar.sh y el paquete portable.
#   configurar.sh [carpeta Game]      sin carpeta, busca el juego en Lutris y en los discos
# Deja el acceso "FIFA 14 Históricos" y abre la ventana del launcher, que baja el parche. Sin escritorio (SSH), o con FIFA14H_TERMINAL=1,
# lo hace en la terminal. FIFA14H_SIN_ABRIR=1: no abre nada (el parche ya lo puso el paquete portable).
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "Corrélo sin sudo."; exit 1; }
export FIFA14H_BASE="${FIFA14H_BASE:-$HOME/.local/share/fifa14-historicos}"
B="$FIFA14H_BASE"; AQUI="$(cd "$(dirname "$0")" && pwd)"
if [ -n "${1:-}" ] || [ ! -s "$B/config/juego" ]; then python3 "$AQUI/motor.py" buscar-juego ${1:+"$1"}; fi
python3 "$AQUI/motor.py" lanzable > /dev/null || { [ $? = 3 ] || exit 1; }      # sin Lutris se puede seguir, pero ya avisó
mkdir -p "$B/bin/yaml" "$B/config"; chmod 700 "$B/config"
if [ ! "$AQUI" -ef "$B/bin" ]; then
  (cd "$AQUI" && find . -type f ! -path '*/__pycache__/*' -print) | while read -r f; do
    m=644; [ ! -x "$AQUI/$f" ] || m=755
    install -D -m$m "$AQUI/$f" "$B/bin/$f.nuevo"; mv -f "$B/bin/$f.nuevo" "$B/bin/$f"
  done
fi
M=(python3 "$B/bin/motor.py")
[ -s "$B/config/deposito.env" ] || [ ! -s "$B/bin/llaves.cif" ] || "${M[@]}" llaves
E="FIFA14-Historicos.desktop"; A="${XDG_DATA_HOME:-$HOME/.local/share}/applications"; mkdir -p "$A"
printf '%s\n' "[Desktop Entry]" "Type=Application" "Name=FIFA 14 Históricos" "Comment=Actualiza el parche y abre el juego" \
  "Exec=\"$B/bin/abrir.sh\"" "Icon=$("${M[@]}" lanzable 2>/dev/null | sed -n 2p)" "Categories=Game;" "Terminal=false" > "$A/$E"
chmod +x "$A/$E"
X="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
if [ -d "$X" ] && [ "$X" != "$HOME" ]; then install -m755 "$A/$E" "$X/$E"; fi
if [ -z "${FIFA14H_SIN_ABRIR:-}" ] && [ -z "${FIFA14H_TERMINAL:-}" ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  setsid -f "$B/bin/abrir.sh" < /dev/null > /dev/null 2>&1
  echo "Listo: se abrió el launcher. Baja el parche, lo instala y abre el juego; no hace falta esperar acá."
else
  if [ -z "${FIFA14H_SIN_ABRIR:-}" ]; then
    "${M[@]}" actualizar | while read -r o resto; do
      case "$o" in PROGRESO) printf '\r  %s   ' "$resto";; LISTO) echo; echo "  listo: $(cat "$B/instalada")";; ERROR) echo; echo "  ERROR: $resto"; exit 1;; esac
    done
  fi
  if "${M[@]}" lanzable > /dev/null 2>&1; then "${M[@]}" lutris poner; fi
fi
echo "Entrá desde \"FIFA 14 Históricos\" (menú o escritorio), o como siempre desde Lutris o Steam."
echo "Para sacar todo y dejar el juego como estaba:  python3 $B/bin/motor.py desinstalar"
