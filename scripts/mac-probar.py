#!/usr/bin/env python3
"""Short, watched DeepSeek test on an Intel Mac, driving LocalMaxxer's engine without the app.

Stops the engine at the first Xid, NVMe timeout or critical memory pressure, and writes everything
to ~/xnu-nvg-work/localmaxxer/prueba/ with fsync, so it survives a panic.
  mac-probar.py [--sin-turbo] [--tokens N] [--solo-arranque] [--varias]
--varias asks several questions in one session, so the expert cache has time to fill.
"""
import json, os, queue, re, struct, subprocess, sys, threading, time

HOME = os.path.expanduser("~")
ENGINE = os.environ.get("LMX_ENGINE", HOME + "/Desktop/Motores/LocalMaxxer.app/Contents/Resources/engine/lmx-engine")
MODELS = os.environ.get("LMX_MODELS", HOME + "/Library/Application Support/LocalMaxxer/models")
OUT = HOME + "/xnu-nvg-work/localmaxxer/prueba"
LOCK = HOME + "/xnu-nvg-work/.gpu-lock"
MODEL, VARIANT = "deepseek-v4.1-flash", "ud_iq1_s"
BAD = re.compile(r"NVRM: Xid|nvme.*(timeout|timed out|controller fatal|reset)|present stall", re.I)

turbo = "--sin-turbo" not in sys.argv
ntok = int(sys.argv[sys.argv.index("--tokens") + 1]) if "--tokens" in sys.argv else 24
ASK = "¿Cuál es la capital de Perú? Responde en una frase."
ASKS = [ASK]
if "--varias" in sys.argv:
    ASKS = [ASK, ASK, "Explica en dos frases por qué el cielo es azul.", "¿Cuánto es 17 por 23? Responde solo el número.", ASK]
os.makedirs(OUT, exist_ok=True)
log = open(f"{OUT}/{time.strftime('%Y%m%d-%H%M%S')}-{'turbo' if turbo else 'sin-turbo'}.log", "a")
guard = threading.Lock()
proc = None
reason = []

def say(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    with guard:
        print(line, flush=True)
        log.write(line + "\n"); log.flush(); os.fsync(log.fileno())

def stop(why):
    reason.append(why)
    say("PARADA:", why)
    if proc: proc.kill()

def out(*cmd):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception: return ""

def kernel():
    p = subprocess.Popen(["/usr/bin/log", "stream", "--style", "compact", "--predicate",
        'eventMessage CONTAINS "Xid" OR eventMessage CONTAINS[c] "nvme" OR eventMessage CONTAINS "present stall"'],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    def read():
        for line in p.stdout:
            if line.startswith("Filtering"): continue
            say("kernel:", line.strip()[:300])
            if BAD.search(line): stop("aviso del kernel")
    threading.Thread(target=read, daemon=True).start()
    return p

def watch():
    n = 0
    while proc.poll() is None:
        level = out("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level")
        if level == "4": stop("memoria RAM al límite")
        if n % 5 == 0:
            vram = re.search(r'"vramUsedBytes"=(\d+)', out("/usr/sbin/ioreg", "-l", "-w0"))
            say("ram_presion", level or "?", "swap", out("/usr/sbin/sysctl", "-n", "vm.swapusage"),
                "vram_MB", int(vram.group(1)) >> 20 if vram else "?")
        n += 1
        time.sleep(1)

def send(msg):
    body = json.dumps(msg).encode()
    proc.stdin.write(struct.pack("<I", len(body)) + body); proc.stdin.flush()

frames = queue.Queue()
def reader():
    while True:
        head = proc.stdout.read(4)
        if len(head) < 4: break
        frames.put(json.loads(proc.stdout.read(struct.unpack("<I", head)[0])))
    frames.put(None)

def wait(types, secs):
    end = time.time() + secs
    while True:
        try: m = frames.get(timeout=max(0.1, end - time.time()))
        except queue.Empty: stop(f"sin respuesta en {secs} s"); return None
        if m is None: return None
        if m.get("type") != "tokens": say("motor:", json.dumps(m, ensure_ascii=False)[:600])
        if m.get("type") in types: return m
        if m.get("type") == "tokens":
            if m.get("redo"): text[:] = [m.get("text", "")]  # a redo replaces the whole reply, as in the app
            else: text.append(m.get("text", ""))

mac = sys.platform == "darwin"
if mac:
    try: os.mkdir(LOCK)
    except FileExistsError: sys.exit("el cerrojo de GPU está cogido: " + out("/bin/cat", LOCK + "/owner"))
    open(LOCK + "/owner", "w").write("Adaptar LocalMaxxer a Mac Intel: prueba DeepSeek\n")
text, klog, code = [], None, 1
try:
    if mac:
        klog = kernel()
        dev = out("/bin/df", "-P", MODELS).split("\n")[-1].split()[0]
        say("disco del modelo:", dev, " ".join(l.strip() for l in out("/usr/sbin/diskutil", "info", dev).splitlines()
            if re.search(r"Protocol:|Solid State:|Device / Media Name:", l)))
    err = open(log.name + ".motor", "a")
    proc = subprocess.Popen([ENGINE, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                            env=dict(os.environ, LMX_MODELS=MODELS))
    threading.Thread(target=reader, daemon=True).start()
    if mac: threading.Thread(target=watch, daemon=True).start()
    wait({"hello"}, 30)
    if "--solo-arranque" in sys.argv:
        send({"type": "hello", "id": "h"}); wait({"hello"}, 30); code = 0
    else:
        t0 = time.time()
        send({"type": "load", "id": "l", "model": MODEL, "variant": VARIANT, "context": 16384, "turbo": turbo})
        state = None
        while True:
            state = wait({"model_state", "error"}, 900)
            if state is None or state.get("type") == "error" or state.get("id") == "l": break
        if state and state.get("loaded"):
            say(f"cargado en {time.time() - t0:.0f} s")
            good = 0
            for n, ask in enumerate(ASKS, 1):
                text.clear()
                send({"type": "generate", "id": "g", "model": MODEL, "variant": VARIANT, "turbo": turbo, "context": 16384,
                      "effort": "off", "max_tokens": ntok, "messages": [{"role": "user", "content": ask}]})
                done = wait({"done", "error"}, 600)
                say(f"pregunta {n}:", ask)
                say("respuesta:", repr("".join(text)))
                if not done or done.get("type") != "done": break
                st = done.get("stats", {})
                say(f"RESULTADO turbo={turbo} n={n} tokens={st.get('tokens')} t/s={st.get('tok_s', 0):.2f} primer_token_ms={st.get('ttft_ms', 0):.0f}")
                good += 1
            if good == len(ASKS): code = 0
finally:
    if proc and proc.poll() is None:
        try: send({"type": "shutdown"}); proc.wait(30)
        except Exception: proc.kill()
    if klog: klog.kill()
    if mac:
        try: os.remove(LOCK + "/owner"); os.rmdir(LOCK)
        except OSError: pass
say("FIN", "PASS" if code == 0 and not reason else "FAIL " + "; ".join(reason))
sys.exit(code if not reason else 1)
