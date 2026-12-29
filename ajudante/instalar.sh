#!/bin/bash
# Instala o ajudante dos Cortes Roblox no Mac (ou Linux). Uso: instalar.sh ENDERECO_DO_PAINEL CHAVE   |   instalar.sh remover
# Tudo fica em ~/.cortes-roblox. Não pede senha de administrador.
set -euo pipefail
PASTA="$HOME/.cortes-roblox"
NOME="com.cortesroblox.ajudante"
PLIST="$HOME/Library/LaunchAgents/$NOME.plist"
FONTE="${CORTES_FONTE:-https://raw.githubusercontent.com/srconte/postautomatico/HEAD/ajudante}"

parar() {
  if [ "$(uname -s)" = Darwin ]; then launchctl bootout "gui/$(id -u)/$NOME" 2>/dev/null || true; fi
}

if [ "${1:-}" = remover ]; then
  parar; rm -f "$PLIST"; rm -rf "$PASTA"; echo "Ajudante removido."; exit 0
fi
PAINEL="${1:-}"; CHAVE="${2:-}"
if ! [[ "$PAINEL" =~ ^https?://[A-Za-z0-9.:_-]+$ && "$CHAVE" =~ ^[A-Za-z0-9_-]{20,}$ ]]; then
  echo "Copie o comando inteiro que aparece no painel, em Buscar vídeos."; exit 1
fi
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) DENO=aarch64-apple-darwin; YT=yt-dlp_macos;;
  Darwin-x86_64) DENO=x86_64-apple-darwin; YT=yt-dlp_macos;;
  Linux-x86_64) DENO=x86_64-unknown-linux-gnu; YT=yt-dlp_linux;;
  *) echo "Este computador não é compatível."; exit 1;;
esac
echo "Instalando o ajudante (uns 100 MB, 1 ou 2 minutos)..."
mkdir -p "$PASTA"; chmod 700 "$PASTA"; cd "$PASTA"
parar
baixa() { curl -fL --retry 3 --progress-bar -o "$2.novo" "$1" && mv "$2.novo" "$2"; }
baixa "https://github.com/denoland/deno/releases/latest/download/deno-$DENO.zip" deno.zip
unzip -oq deno.zip && rm deno.zip
baixa "https://github.com/yt-dlp/yt-dlp/releases/latest/download/$YT" yt-dlp
baixa "$FONTE/ajudante.js" ajudante.js
chmod +x deno yt-dlp
printf '{"painel": "%s", "chave": "%s"}\n' "$PAINEL" "$CHAVE" > config.json; chmod 600 config.json

SITE="${PAINEL#*://}"
ARGS=("$PASTA/deno" run --no-prompt "--allow-net=$SITE" "--allow-read=$PASTA" "--allow-write=$PASTA" "--allow-run=$PASTA/yt-dlp" "$PASTA/ajudante.js" "$PASTA")
if [ "$(uname -s)" = Darwin ]; then
  mkdir -p "$(dirname "$PLIST")"
  {
    echo '<?xml version="1.0" encoding="UTF-8"?>'
    echo '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
    echo "<plist version=\"1.0\"><dict><key>Label</key><string>$NOME</string><key>ProgramArguments</key><array>"
    for a in "${ARGS[@]}"; do echo "<string>$a</string>"; done
    echo "</array><key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>30</integer>"
    echo "<key>StandardOutPath</key><string>$PASTA/registro.txt</string><key>StandardErrorPath</key><string>$PASTA/registro.txt</string></dict></plist>"
  } > "$PLIST"
  for i in 1 2 3 4 5 6; do  # numa reinstalação, o Mac demora uns segundos para soltar o ajudante antigo
    if launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null; then break; fi
    if [ "$i" = 6 ]; then echo "O Mac não deixou ligar o ajudante. Reinicie o computador: ele liga sozinho."; exit 1; fi
    sleep 2
  done
  echo "Pronto! O ajudante está ligado e abre sozinho com o Mac. Pode fechar esta janela e voltar ao painel."
else
  echo "Pronto! Para ligar:"; printf '%q ' "${ARGS[@]}"; echo
fi
