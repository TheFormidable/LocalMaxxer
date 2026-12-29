#!/bin/bash
# Downloads DeepSeek V4.1 Flash (236 GB) with LocalMaxxer's own downloader, without opening the app.
# It keeps going after the terminal closes, resumes where it stopped, and the app picks it up.
#   mac-deepseek.sh          start or resume
#   mac-deepseek.sh estado   how far it got
set -euo pipefail
main() {
APP=${LMX_APP:-$HOME/Desktop/Motores/LocalMaxxer.app}
ENGINE=${LMX_ENGINE:-$APP/Contents/Resources/engine/lmx-engine}
DATA=${LMX_DATA:-$HOME/Library/Application Support/LocalMaxxer}
DIR=$DATA/models/deepseek-v4.1-flash/unsloth-UD-IQ1_S
JOB=$DATA/downloader/deepseek-v4.1-flash__ud_iq1_s.json
if [ "${1:-}" = estado ]; then cat "$JOB.status" 2>/dev/null || echo "sin empezar"; echo; return 0; fi
[ -x "$ENGINE" ] || { echo "mac-deepseek: falta LocalMaxxer ($APP): primero mac-intel.sh" >&2; return 1; }
mkdir -p "$DIR" "$DATA/downloader"
if [ "$(uname -s)" = Darwin ]; then
  info=$(diskutil info "$(df -P "$DIR" | awk 'NR==2{print $1}')")
  printf '%s\n' "$info" | grep -E 'Protocol:|Solid State:' || true
  if printf '%s\n' "$info" | grep -qE 'Protocol: +USB|Solid State: +No'; then
    echo "mac-deepseek: DeepSeek necesita un SSD interno (NVMe); no se descarga" >&2; return 1
  fi
fi
free=$(df -Pk "$DIR" | awk 'NR==2{print $4}')
have=$(du -sk "$DIR" | cut -f1)
[ $((free + have)) -ge ${LMX_MIN_KB:-245000000} ] || { echo "mac-deepseek: faltan GB libres (se necesitan unos 250)" >&2; return 1; }
cat > "$JOB.new" <<JSON
{"model":"deepseek-v4.1-flash","variant":"ud_iq1_s","dir":"$DIR","repo":"unsloth/DeepSeek-V4.1-Flash-1214-GGUF","revision":"d84dcdef7b153330554f89c54070152486b12b8f","after":"deepseek","app":"$ENGINE","recheck":false,"files":[
    {"name":"starts.bin","url":"https://github.com/LocalMaxxer/LocalMaxxer/releases/download/v0.3.0/deepseek-v4.1-flash-starts.bin","bytes":74201784,"sha256":"25a4240aed4f814383e6d98f2b7b6832f22f7f4d0618924c78e797c77a85ceb3"},
    {"name":"standins.bin","url":"https://github.com/LocalMaxxer/LocalMaxxer/releases/download/v0.3.0/deepseek-v4.1-flash-standins.bin","bytes":708771840,"sha256":"e6bbd2464a29f26971c7a973a436104425282833c0231edeb4e0a3dbde5f05ce"},
    {"name":"drafter.bin","url":"https://github.com/LocalMaxxer/LocalMaxxer/releases/download/v0.3.0/deepseek-v4.1-flash-drafter.bin","bytes":2139521024,"sha256":"c004f05a7b42c60f64a940122ba08bc460556b40178c2e9c3d5a02f814d5e167"},
    {"name":"DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00001-of-00005.gguf","url":"https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1214-GGUF/resolve/d84dcdef7b153330554f89c54070152486b12b8f/UD-IQ1_S/DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00001-of-00005.gguf","bytes":5782365,"sha256":"db57d7c49eae10aeb69c8b15ebfe103716b22e8bebe247de19456f3396f8c6e8"},
    {"name":"DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00002-of-00005.gguf","url":"https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1214-GGUF/resolve/d84dcdef7b153330554f89c54070152486b12b8f/UD-IQ1_S/DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00002-of-00005.gguf","bytes":49120285760,"sha256":"ca57e3c3ff9bb4181b349c55e8da6ccba8ee25fa8ae5366801a3c35d227a95c5"},
    {"name":"DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00003-of-00005.gguf","url":"https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1214-GGUF/resolve/d84dcdef7b153330554f89c54070152486b12b8f/UD-IQ1_S/DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00003-of-00005.gguf","bytes":48899707968,"sha256":"dc2afbeda2a6ffc1fa8a214efd8517c7f0a709885e1ae9cd8357dc29183231ce"},
    {"name":"DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00004-of-00005.gguf","url":"https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1214-GGUF/resolve/d84dcdef7b153330554f89c54070152486b12b8f/UD-IQ1_S/DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00004-of-00005.gguf","bytes":24358546240,"sha256":"389ee98fcaa99d103585c9bd869b8fbf9469b968697466a9b74333a79948481c"},
    {"name":"DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00005-of-00005.gguf","url":"https://huggingface.co/unsloth/DeepSeek-V4.1-Flash-1214-GGUF/resolve/d84dcdef7b153330554f89c54070152486b12b8f/UD-IQ1_S/DeepSeek-V4.1-Flash-1214-UD-IQ1_S-00005-of-00005.gguf","bytes":110595290592,"sha256":"64315411878314acf0910127e2c8693ad854d37517953218bf9570ac8bff5371"}
]}
JSON
mv "$JOB.new" "$JOB"
rm -f "$JOB.status"
"$ENGINE" download "$JOB" </dev/null >"$JOB.log" 2>&1 &
pid=
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 1
  pid=$(sed -n 's/.*"pid": *\([0-9]*\).*/\1/p' "$JOB.status" 2>/dev/null || true)
  [ -z "$pid" ] || break
done
[ -n "$pid" ] || { echo "mac-deepseek: la descarga no arrancó; ver $JOB.log" >&2; return 1; }
if command -v caffeinate >/dev/null; then nohup caffeinate -is -w "$pid" >/dev/null 2>&1 </dev/null & fi
cat "$JOB.status"; echo
echo "Descargando en segundo plano. Si reinicias, abre LocalMaxxer y sigue sola."
}
main "$@" </dev/null
