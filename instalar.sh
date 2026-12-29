#!/usr/bin/env bash
# Instala FIFA 14 Históricos en Linux. Se corre una sola vez, como usuario común (sin sudo):   bash instalar.sh [carpeta Game]
#   curl -fsSL https://raw.githubusercontent.com/AngeloAscheri/fifa14-launcher/main/instalar.sh | bash
# Baja el paquete del launcher y lo configura (configurar.sh): queda abierta la ventana que baja el parche, lo instala y abre el juego.
# FIFA14H_PAQUETE: de dónde sale FIFA14-Launcher-Linux.tar.gz (dirección o archivo).
PAQUETE="https://github.com/AngeloAscheri/fifa14-launcher/releases/latest/download/FIFA14-Launcher-Linux.tar.gz"
set -euo pipefail
main() {
  [ "$(id -u)" != 0 ] || { echo "Corrélo sin sudo."; exit 1; }
  local U="${FIFA14H_PAQUETE:-$PAQUETE}" T; T="$(mktemp -d)"; trap "rm -rf '$T'" EXIT
  [ -n "$U" ] || { echo "Todavía no hay un lugar de descarga: indicá el paquete con FIFA14H_PAQUETE=/ruta/a/FIFA14-Launcher-Linux.tar.gz"; exit 1; }
  if [ -f "$U" ]; then tar xzf "$U" -C "$T"; else echo "Bajando el launcher..."; curl -fsSL "$U" | tar xz -C "$T"; fi
  bash "$T/FIFA14-Launcher-Linux/configurar.sh" "$@" < /dev/null
}
main "$@"
