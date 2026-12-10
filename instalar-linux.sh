#!/usr/bin/env bash
# Instala o JARVIS no Linux (Ubuntu, Debian, Mint, Pop!_OS…). Rode uma vez: ./instalar-linux.sh
# Instala os pacotes do sistema, cria o ambiente Python em .venv e põe o JARVIS no menu de aplicativos.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
PASTA="$(pwd)"

SUDO=""
[ "$(id -u)" -ne 0 ] && SUDO="sudo"

PACOTES="python3 python3-venv python3-tk python3-pil python3-pil.imagetk python3-numpy python3-xlib \
python3-pyatspi gir1.2-atspi-2.0 at-spi2-core gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 \
xdotool xclip pulseaudio-utils playerctl tesseract-ocr tesseract-ocr-por espeak-ng libportaudio2 \
libsecret-tools xdg-utils xdg-user-dirs"

if command -v apt-get >/dev/null; then
    echo "==> Instalando pacotes do sistema (apt)…"
    $SUDO apt-get update -q
    $SUDO apt-get install -y -q $PACOTES
else
    echo "!! Este script instala pacotes com apt (Ubuntu/Debian). No seu sistema, instale o equivalente a:"
    echo "   $PACOTES"
    echo "   (Fedora: dnf; Arch: pacman). Depois rode este script de novo para criar o ambiente Python."
    command -v python3 >/dev/null || exit 1
fi

echo "==> Criando o ambiente Python em .venv…"
# --system-site-packages: usa o tkinter, o Xlib e o AT-SPI instalados pelo sistema
# o Python do sistema (/usr/bin), que enxerga os pacotes do apt (um python do pyenv/conda não enxergaria)
PYSIS=${JARVIS_PYTHON:-/usr/bin/python3}; [ -x "$PYSIS" ] || PYSIS=python3  # JARVIS_PYTHON: escolher outro
"$PYSIS" -m venv --system-site-packages .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q faster-whisper sounddevice piper-tts psutil pystray

echo "==> Pondo o JARVIS no menu de aplicativos…"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/jarvis.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=JARVIS
Comment=Assistente pessoal por voz
Exec="$PASTA/abrir-jarvis.sh"
Icon=audio-input-microphone
Terminal=false
Categories=Utility;
EOF
chmod +x "$PASTA/abrir-jarvis.sh"

if ! command -v ollama >/dev/null; then
    echo
    echo "!! O Ollama (o modelo de IA local) não está instalado. Para instalar:"
    echo "     curl -fsSL https://ollama.com/install.sh | sh"
    echo "     ollama pull qwen3:14b"
    echo "   (ou use o Gemini/Codex nas Configurações do JARVIS)"
fi
if [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
    echo
    echo "!! Sua sessão é Wayland. Para o JARVIS controlar janelas (focar, digitar, salvar), entre na sessão"
    echo "   “Xorg”/“X11” na tela de login (engrenagem no canto). No Wayland o resto funciona, mas o controle"
    echo "   de janelas só vale para apps que rodam pelo XWayland."
fi
echo
echo "Pronto! Abra pelo menu de aplicativos (JARVIS) ou rode: ./abrir-jarvis.sh"
