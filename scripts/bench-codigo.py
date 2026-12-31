#!/usr/bin/env python3
"""Coding benchmark for local AIs, one model at a time, with hidden tests.

  bench-codigo.py NAME --url http://127.0.0.1:8080 --cmd "server command..." [--model ID]
  bench-codigo.py NAME --lmx MODEL VARIANT [--turbo]
  bench-codigo.py --comprobar            run the reference solutions against the tests (no AI)
  Options: --real CHECKOUT (two real driver fixes), --solo id,id, --pensar, --max-tokens N

Watches the kernel log and memory pressure like mac-probar.py, takes the GPU lock,
and writes everything to ~/xnu-nvg-work/bench-codigo/.
"""
import argparse, json, os, queue, re, shlex, shutil, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request

HOME = os.path.expanduser("~")
OUT = os.environ.get("BENCH_OUT", HOME + "/xnu-nvg-work/bench-codigo")
LOCK = HOME + "/xnu-nvg-work/.gpu-lock"
BAD = re.compile(r"NVRM: Xid|nvme.*(timeout|timed out|controller fatal|reset)|present stall", re.I)
MAC = sys.platform == "darwin"

# Each task: (id, language, prompt, test code, reference solution)
TASKS = [
("duracion", "py",
 "Escribe en Python `parse_duration(s)` que convierta textos como '1h30m', '2d', '45s', '1d2h3m4s' a segundos (int). "
 "Las unidades son d, h, m, s, van en ese orden, cada una como mucho una vez. Texto vacío o mal formado: lanza ValueError.",
 """
assert parse_duration('1h30m')==5400 and parse_duration('2d')==172800 and parse_duration('1d2h3m4s')==93784
for bad in ['', 'h', '1x', '30m1h', '1h1h', '1h ', '-1s', '1.5h']:
    try: parse_duration(bad)
    except ValueError: pass
    else: raise AssertionError(bad)
""",
 """
import re
def parse_duration(s):
    m=re.fullmatch(r'(?:(\\d+)d)?(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?',s)
    if not s or not m: raise ValueError(s)
    return sum(int(v or 0)*k for v,k in zip(m.groups(),(86400,3600,60,1)))
"""),
("lru-ttl", "py",
 "Escribe en Python la clase `TTLCache(capacity, ttl, clock)`: `put(k, v)` y `get(k)` (devuelve None si no está o caducó). "
 "`clock` es una función sin argumentos que da el tiempo actual. Una entrada caduca cuando han pasado `ttl` o más desde su último put. "
 "Al superar la capacidad se desaloja primero cualquier entrada caducada; si no hay, la usada hace más tiempo (get y put cuentan como uso).",
 """
t=[0]; c=TTLCache(2,10,lambda:t[0])
c.put('a',1); c.put('b',2); assert c.get('a')==1
c.put('c',3); assert c.get('b') is None and c.get('a')==1 and c.get('c')==3
t[0]=10; assert c.get('a') is None
t[0]=0; c=TTLCache(2,10,lambda:t[0]); c.put('a',1); t[0]=5; c.put('b',2); assert c.get('a')==1
t[0]=11; c.put('c',3); assert c.get('b')==2 and c.get('c')==3
c.put('b',9); t[0]=20; assert c.get('b')==9
""",
 """
from collections import OrderedDict
class TTLCache:
    def __init__(s,capacity,ttl,clock): s.c,s.t,s.now,s.d=capacity,ttl,clock,OrderedDict()
    def get(s,k):
        e=s.d.get(k)
        if e is None: return None
        if s.now()-e[1]>=s.t: del s.d[k]; return None
        s.d.move_to_end(k); return e[0]
    def put(s,k,v):
        s.d[k]=(v,s.now()); s.d.move_to_end(k)
        if len(s.d)>s.c:
            dead=[x for x,e in s.d.items() if s.now()-e[1]>=s.t]
            if dead: del s.d[dead[0]]
            else: s.d.popitem(last=False)
"""),
("expresion", "py",
 "Escribe en Python `evaluate(expr)` que calcule una expresión aritmética con + - * /, paréntesis, números enteros y decimales, "
 "menos unario y espacios, respetando la precedencia. No uses eval, exec, ast ni compile. Expresión mal formada: ValueError.",
 """
for e,v in [('1+2*3',7),('(1+2)*3',9),('-3+5',2),('2*-3',-6),('-(2+3)*4',-20),('10/4',2.5),(' 7 - 2 - 1 ',4),('8/4/2',1),('1.5*4',6),('--2',2),('((((5))))',5)]:
    assert abs(evaluate(e)-v)<1e-9,(e,evaluate(e))
for bad in ['', '1+', '(1', '1)', '2 3', 'a+1', '*2', '()']:
    try: evaluate(bad)
    except ValueError: pass
    else: raise AssertionError(bad)
""",
 """
import re
def evaluate(x):
    if not re.fullmatch(r'(\\s*(\\d+(\\.\\d+)?|[-+*/()]))*\\s*',x): raise ValueError(x)
    t=re.findall(r'\\d+(?:\\.\\d+)?|[-+*/()]',x); i=0
    def peek(): return t[i] if i<len(t) else None
    def take():
        nonlocal i; i+=1; return t[i-1]
    def atom():
        c=peek()
        if c is None: raise ValueError(x)
        take()
        if c=='-': return -atom()
        if c=='(':
            v=add()
            if peek()!=')': raise ValueError(x)
            take(); return v
        if c[0].isdigit(): return float(c)
        raise ValueError(x)
    def mul():
        v=atom()
        while peek() in ('*','/'):
            if take()=='*': v*=atom()
            else: v/=atom()
        return v
    def add():
        v=mul()
        while peek() in ('+','-'):
            if take()=='+': v+=mul()
            else: v-=mul()
        return v
    v=add()
    if i!=len(t): raise ValueError(x)
    return v
"""),
("orden-deps", "py",
 "Escribe en Python `build_order(deps)`: `deps` es un dict {paquete: lista de paquetes de los que depende}. Devuelve una lista con todos "
 "los paquetes (incluidos los que solo aparecen como dependencia) en orden de construcción; entre los que ya se pueden construir, "
 "siempre el menor alfabéticamente. Si hay un ciclo, lanza ValueError.",
 """
assert build_order({'app':['lib','util'],'lib':['util'],'z':[]})==['util','lib','app','z']
assert build_order({'b':['a'],'c':[]})==['a','b','c']
assert build_order({})==[]
assert build_order({'a':['x','x']})==['x','a']
for bad in [{'a':['a']},{'a':['b'],'b':['c'],'c':['a']}]:
    try: build_order(bad)
    except ValueError: pass
    else: raise AssertionError(bad)
""",
 """
import heapq
def build_order(deps):
    need={k:set(v) for k,v in deps.items()}
    for v in deps.values():
        for d in v: need.setdefault(d,set())
    users={}
    for k,v in need.items():
        for d in v: users.setdefault(d,[]).append(k)
    ready=[k for k,v in need.items() if not v]; heapq.heapify(ready); out=[]
    while ready:
        k=heapq.heappop(ready); out.append(k)
        for u in users.get(k,[]):
            need[u].discard(k)
            if not need[u]: heapq.heappush(ready,u)
    if len(out)!=len(need): raise ValueError('cycle')
    return out
"""),
("arreglar-bug", "py",
 "Esta función de Python debe devolver el primer índice de `x` en la lista ordenada `a`, o -1. Tiene errores. Devuelve la función corregida, O(log n):\n"
 "```python\ndef first_index(a, x):\n    lo, hi = 0, len(a) - 1\n    while lo < hi:\n        mid = (lo + hi + 1) // 2\n        if a[mid] <= x:\n            lo = mid\n        else:\n            hi = mid\n    return lo if a[lo] == x else -1\n```",
 """
assert first_index([],1)==-1 and first_index([1],1)==0 and first_index([1],2)==-1
assert first_index([1,2,2,2,3],2)==1 and first_index([2,2],2)==0 and first_index([1,3],2)==-1 and first_index([1,3],0)==-1 and first_index([1,3],9)==-1
class L(list):
    n=0
    def __getitem__(s,i): L.n+=1; return list.__getitem__(s,i)
assert first_index(L([7]*100000),7)==0 and L.n<100
""",
 """
def first_index(a,x):
    lo,hi=0,len(a)
    while lo<hi:
        m=(lo+hi)//2
        if a[m]<x: lo=m+1
        else: hi=m
    return lo if lo<len(a) and a[lo]==x else -1
"""),
("c-anillo", "c",
 "En C11, escribe un búfer circular de bytes. Solo las funciones y el tipo, sin main:\n"
 "typedef struct { uint8_t *data; size_t cap, head, len; } ring_t;\n"
 "void ring_init(ring_t *r, uint8_t *storage, size_t cap);\n"
 "size_t ring_write(ring_t *r, const uint8_t *src, size_t n); // escribe lo que quepa y devuelve cuánto\n"
 "size_t ring_read(ring_t *r, uint8_t *dst, size_t n); // lee lo que haya, en orden, y devuelve cuánto\n"
 "`cap` puede no ser potencia de 2. Incluye los #include necesarios.",
 """
#include <assert.h>
int main(void){ uint8_t s[5],o[16]; ring_t r; ring_init(&r,s,5);
 assert(ring_read(&r,o,4)==0);
 assert(ring_write(&r,(const uint8_t*)"abcdefg",7)==5); assert(ring_write(&r,(const uint8_t*)"z",1)==0);
 assert(ring_read(&r,o,3)==3 && !memcmp(o,"abc",3));
 assert(ring_write(&r,(const uint8_t*)"XYZW",4)==3);
 assert(ring_read(&r,o,16)==5 && !memcmp(o,"deXYZ",5));
 for(int i=0;i<1000;i++){ uint8_t in[3]={i,i+1,i+2}; assert(ring_write(&r,in,3)==3); assert(ring_read(&r,o,3)==3 && !memcmp(o,in,3)); }
 return 0; }
""",
 """
#include <stdint.h>
#include <stddef.h>
#include <string.h>
typedef struct { uint8_t *data; size_t cap, head, len; } ring_t;
void ring_init(ring_t *r, uint8_t *s, size_t cap){ r->data=s; r->cap=cap; r->head=0; r->len=0; }
size_t ring_write(ring_t *r, const uint8_t *src, size_t n){ size_t i=0; for(;i<n&&r->len<r->cap;i++,r->len++) r->data[(r->head+r->len)%r->cap]=src[i]; return i; }
size_t ring_read(ring_t *r, uint8_t *dst, size_t n){ size_t i=0; for(;i<n&&r->len;i++,r->len--){ dst[i]=r->data[r->head]; r->head=(r->head+1)%r->cap; } return i; }
"""),
("c-bloques", "c",
 "En C11, para un asignador de memoria de GPU, escribe solo estas funciones (sin main, con sus #include):\n"
 "int align_up(uint64_t v, uint64_t a, uint64_t *out); // redondea v hacia arriba a múltiplo de a (potencia de 2); devuelve 0, o -1 si a no es potencia de 2 o hay desbordamiento\n"
 "uint64_t pages_needed(uint64_t offset, uint64_t size, uint64_t page); // cuántas páginas de tamaño `page` (potencia de 2) toca el rango [offset, offset+size); 0 si size es 0. offset+size cabe en 64 bits.",
 """
#include <assert.h>
int main(void){ uint64_t o=1;
 assert(align_up(0,4096,&o)==0&&o==0); assert(align_up(1,4096,&o)==0&&o==4096); assert(align_up(4096,4096,&o)==0&&o==4096);
 assert(align_up(5,0,&o)==-1); assert(align_up(5,3,&o)==-1); assert(align_up(UINT64_MAX,2,&o)==-1); assert(align_up(UINT64_MAX,1,&o)==0&&o==UINT64_MAX);
 assert(pages_needed(0,0,4096)==0); assert(pages_needed(100,0,4096)==0); assert(pages_needed(0,1,4096)==1);
 assert(pages_needed(4095,2,4096)==2); assert(pages_needed(4096,4096,4096)==1); assert(pages_needed(1,8192,4096)==3);
 assert(pages_needed(UINT64_MAX-10,10,4096)==1);
 return 0; }
""",
 """
#include <stdint.h>
int align_up(uint64_t v,uint64_t a,uint64_t *o){ if(!a||(a&(a-1))||v>UINT64_MAX-(a-1)) return -1; *o=(v+a-1)&~(a-1); return 0; }
uint64_t pages_needed(uint64_t off,uint64_t n,uint64_t p){ return n? (off+n-1)/p - off/p + 1 : 0; }
"""),
]



# ---------------------------------------------------------------------------------------------------------------
# Two real tasks from the driver's history (--real CHECKOUT). The source stays in that checkout: nothing of it is
# copied here. Each model gets the code as it was before the fix and is judged by the test the fix came with.
DMA_FIX, PRESENT_FIX = "8e806771", "cc53957b"
REPO = None
CFLAGS = ["-std=c11", "-Wall", "-Wextra", "-Wpedantic", "-Wconversion", "-Wno-sign-conversion", "-g", "-O1"]


def git(rev_path):
    return subprocess.run(["git", "-C", REPO, "show", rev_path], capture_output=True, text=True, check=True).stdout


def function(source, head):
    """The function that starts with `head`, up to the closing brace in column one."""
    a = source.index("\n" + head) + 1
    b = source.index("\n}\n", a) + 3
    return a, b, source[a:b]


def block(source, head):
    a = source.index(head)
    return source[a:source.index("\n};\n", a) + 4]


def real_tasks():
    kpi = git(DMA_FIX + "~1:kernel/xnu/kpi/nvxnu_kpi_iokit.cpp")
    old = kpi[kpi.index('extern "C" void *nvxnu_kpi_dma_map('):kpi.index('extern "C" void nvxnu_kpi_dma_unmap(')]
    dma = ("Driver de GPU en el kernel de macOS. Fallo real: al fijar 15 GiB de memoria, esta función tardó tanto con el cerrojo "
           "tomado que el watchdog de WindowServer cerró la sesión. `gen64IOVMSegments` recorre toda la racha contigua desde el "
           "offset pedido para calcular la longitud del segmento.\n```cpp\n" + old + "```\n"
           "Arréglalo sacando la lógica a una cabecera en C11 puro, `nvxnu_dma_fill.h`, probable en el host, con exactamente:\n"
           "typedef int (*nvxnu_seg_fn)(void *ctx, unsigned long long off, unsigned long long *addr, unsigned long long *len); "
           "// segmento que empieza en el byte off: dirección de bus y longitud; distinto de 0 si falla\n"
           "static inline int nvxnu_dma_fill(nvxnu_seg_fn seg, void *ctx, unsigned long long pages, unsigned long long page, "
           "unsigned long long *bus); // una dirección por página; 0 si bien, distinto de 0 si falla\n"
           "Entrega solo la cabecera completa.")
    core = git(PRESENT_FIX + "~1:kernel/accel/src/nvga_core.c")
    hdr = git(PRESENT_FIX + ":kernel/accel/src/nvga_core.h")
    types = "\n".join(block(hdr, h) for h in ("struct nvga_hold {", "enum nvga_present_state", "struct nvga_tx {", "struct nvga_head {"))
    present = ("Driver de pantalla. Fallo real: el Mac se congeló porque la cola de presentación esperaba sin fin un cuadro que nunca "
               "quedó listo (un escritor que no avisa o un bloqueo de CPU sin soltar), y WindowServer espera detrás.\n"
               "Cambia `nvga_present_tick` así: un cuadro en cola (NVGA_TX_WAITING) que no ha llegado a la pantalla "
               "NVGA_PRESENT_STALL_NS (ya definido, 5 s) después de t_commit se descarta sin escanear (tx_drop y q_compact), se "
               "escribe UNA línea de registro que contenga la palabra \"stall\", se suma g->stats.present_stalled y el siguiente "
               "cuadro de la cola se atiende en la misma llamada. Un cuadro ya entregado a la pantalla (FLIPPED) sin vblank "
               "durante ese tiempo (desde t_flip) se conserva y se anota una sola vez (usa stall_said; la línea contiene "
               "\"stall\"). Un cuadro que ya está listo nunca se descarta por viejo. No cambies lo demás del comportamiento.\n"
               "Ayudantes ya definidos: `static uint64_t now(struct nvga *g)`, `static void lg(struct nvga *g, const char *msg, "
               "const struct nvga_plane *p, uint64_t a, uint64_t b)`, `static struct nvga_plane *find(struct nvga *g, uint32_t surface, "
               "uint32_t plane)`, `static int plane_ready(struct nvga *g, struct nvga_plane *p)`, `static void tx_drop(struct nvga *g, "
               "struct nvga_tx *t)`, `static void q_compact(struct nvga_head *h)`, `static void diag_flip(struct nvga *g, uint32_t head, "
               "struct nvga_plane *p, int waited)`. Compila con -Wall -Wextra -Wconversion -Werror.\n"
               "Tipos:\n```c\n" + types + "\n```\nFunción actual:\n```c\n" + function(core, "void nvga_present_tick(")[2] + "```\n"
               "Entrega solo `nvga_present_tick` completa y, si quieres, funciones `static` auxiliares; sin includes ni tipos.")
    fixed = git(PRESENT_FIX + ":kernel/accel/src/nvga_core.c")
    ref = function(fixed, "static int present_stalled(")[2] + function(fixed, "void nvga_present_tick(")[2]
    return [("real-dma", "dma", dma, "", git(DMA_FIX + ":kernel/xnu/include/nvxnu_dma_fill.h")),
            ("real-pantalla", "present", present, "", ref)]


def check_real(kind, code):
    d = os.path.realpath(tempfile.mkdtemp(prefix="bench-"))
    try:
        if kind == "dma":
            open(d + "/nvxnu_dma_fill.h", "w").write("#include <stddef.h>\n" + code)
            open(d + "/t.c", "w").write(git(DMA_FIX + ":kernel/xnu/host/test_dma_fill.c"))
            srcs = ["-I", d, d + "/t.c"]
        else:
            tar = subprocess.run(["git", "-C", REPO, "archive", PRESENT_FIX, "kernel/accel"], capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", d], input=tar, check=True)
            core = git(PRESENT_FIX + "~1:kernel/accel/src/nvga_core.c")
            a, b, _ = function(core, "void nvga_present_tick(")
            x = d + "/kernel/accel/"
            open(x + "src/nvga_core.c", "w").write(core[:a] + code.strip() + "\n" + core[b:])
            srcs = ["-I", x + "include", "-I", x + "src", x + "src/nvga_core.c", x + "host/test_nvga_core.c"]
        why = ""
        for strict in (True, False):
            cc = subprocess.run(["cc"] + CFLAGS + (["-Werror"] if strict else ["-w"]) + srcs + ["-o", d + "/t"],
                                capture_output=True, text=True, timeout=120)
            if cc.returncode:
                errs = [l for l in cc.stderr.splitlines() if "error" in l]
                why = f"no compila ({len(errs)} errores): " + (errs[0][-200:] if errs else cc.stderr[-200:])
                if strict: continue
                return False, why
            p = subprocess.run(boxed(d, [d + "/t"]), capture_output=True, text=True, timeout=60, cwd=d)
            if p.returncode:
                return False, "falla la prueba: " + (p.stdout + p.stderr).strip()[-300:]
            return True, "" if strict else "pasa, pero con avisos que el proyecto no admite: " + why
    except subprocess.TimeoutExpired:
        return False, "se quedó colgado"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def boxed(d, run):
    if MAC and os.path.exists("/usr/bin/sandbox-exec"):
        return ["/usr/bin/sandbox-exec", "-p",
                f'(version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (subpath "{d}") (literal "/dev/null"))'] + run
    return run

def check(lang, code, test):
    """Compile/run code plus its test in a throwaway folder, without network on macOS."""
    if lang in ("dma", "present"): return check_real(lang, code)
    d = os.path.realpath(tempfile.mkdtemp(prefix="bench-"))
    try:
        if lang == "py":
            open(d + "/t.py", "w").write(code + "\n" + test)
            run = boxed(d, [sys.executable, "-I", "-B", d + "/t.py"])
        else:
            open(d + "/t.c", "w").write(code + "\n" + test)
            cc = subprocess.run(["cc", "-std=c11", "-include", "string.h", "-o", d + "/t", d + "/t.c"],
                                capture_output=True, text=True, timeout=60)
            if cc.returncode: return False, "no compila: " + cc.stderr.strip().split("\n")[0][-200:]
            run = boxed(d, [d + "/t"])
        p = subprocess.run(run, capture_output=True, text=True, timeout=20, cwd=d,
                           env={"PATH": "/usr/bin:/bin", "HOME": d, "TMPDIR": d})
        return p.returncode == 0, (p.stderr.strip().split("\n")[-1][-200:] if p.returncode else "")
    except subprocess.TimeoutExpired:
        return False, "se quedó colgado"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def extract(text):
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    blocks = re.findall(r"(?s)```[\w+-]*\n(.*?)```", text)
    return blocks[-1] if blocks else text  # the final answer: a model may correct its first block


ap = argparse.ArgumentParser()
ap.add_argument("name", nargs="?")
ap.add_argument("--url"); ap.add_argument("--cmd"); ap.add_argument("--model", default="local")
ap.add_argument("--lmx", nargs=2, metavar=("MODEL", "VARIANT")); ap.add_argument("--turbo", action="store_true")
ap.add_argument("--max-tokens", type=int, default=1200)
ap.add_argument("--comprobar", action="store_true")
ap.add_argument("--real", metavar="CHECKOUT", help="also run the two real tasks taken from this xnu-nvg checkout")
ap.add_argument("--solo", help="only these task ids, comma separated")
ap.add_argument("--pensar", action="store_true", help="let the model think (more tokens)")
ap.add_argument("--recalificar", action="store_true", help="grade the saved answers again, without any AI")
a = ap.parse_args()
if a.real:
    REPO = a.real
    TASKS += real_tasks()
if a.solo:
    TASKS = [t for t in TASKS if t[0] in a.solo.split(",")]
if a.pensar:
    a.max_tokens = max(a.max_tokens, 8000)

if a.comprobar:
    bad = 0
    for tid, lang, _, test, ref in TASKS:
        ok, why = check(lang, ref, test)
        empty = {"py": "def parse_duration(s): return 0", "c": "#include <stdint.h>",
                 "dma": "typedef int (*nvxnu_seg_fn)(void *, unsigned long long, unsigned long long *, unsigned long long *);\n"
                        "static inline int nvxnu_dma_fill(nvxnu_seg_fn s, void *c, unsigned long long n, unsigned long long p, unsigned long long *b)"
                        "{ (void)s; (void)c; (void)n; (void)p; (void)b; return 0; }"}.get(lang)
        if lang == "present":  # the code before the fix must not pass the fix's test
            empty = function(git(PRESENT_FIX + "~1:kernel/accel/src/nvga_core.c"), "void nvga_present_tick(")[2]
        broken, _ = check(lang, empty, test)
        print(tid, "OK" if ok and not broken else f"MAL ref={ok} {why} vacio_pasa={broken}")
        bad += not ok or broken
    sys.exit(1 if bad else 0)

if a.recalificar:  # saved answers are OUT/<date>-<time>-<name>-<task>.txt
    runs = {}
    for f in sorted(os.listdir(OUT)):
        for tid, lang, _, test, _ in TASKS:
            if f.endswith("-" + tid + ".txt"):
                reply = open(f"{OUT}/{f}").read()
                ok, why = check(lang, extract(reply), test)
                cut = "" if "```" in reply else " (sin bloque de código: ¿respuesta cortada o vacía?)"
                run = runs.setdefault(f[:-len(tid) - 5], [0, 0])
                run[0] += ok; run[1] += 1
                print(f, "PASA" if ok else "FALLA", why.replace("\n", " ")[:200], "" if ok else cut)
    for name, (good, total) in runs.items():
        print(f"RECALIFICADO {name}: {good}/{total}")
    print("python", sys.version.split()[0])
    sys.exit(0)

if not a.name or not (a.lmx or (a.url and a.cmd)): ap.error("falta NAME y (--lmx o --url con --cmd)")
os.makedirs(OUT, exist_ok=True)
stamp = time.strftime("%Y%m%d-%H%M%S") + "-" + re.sub(r"\W+", "_", a.name)
log = open(f"{OUT}/{stamp}.log", "a")
guard, reason, proc, klog = threading.Lock(), [], None, None


def say(*x):
    line = time.strftime("%H:%M:%S ") + " ".join(str(v) for v in x)
    with guard:
        print(line, flush=True)
        log.write(line + "\n"); log.flush(); os.fsync(log.fileno())


def stop(why):
    say("PARADA:", why)
    reason.append(why)
    if proc and proc.poll() is None:
        try: os.killpg(proc.pid, 9)
        except OSError: pass


def out(*cmd):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception: return ""


def watch_kernel():
    for line in klog.stdout:
        if BAD.search(line) and not line.startswith("Filtering"): stop("kernel: " + line.strip()[-200:])


peak = {"vram": 0, "swap": 0.0}


def watch_memory():
    while proc and proc.poll() is None and not reason:
        if out("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level") == "4": stop("presión de memoria crítica")
        for v in re.findall(r'"vramUsedBytes"\s*=\s*(\d+)', out("/usr/sbin/ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator")):
            peak["vram"] = max(peak["vram"], int(v) // 1048576)
        m = re.search(r"used = ([\d.]+)M", out("/usr/sbin/sysctl", "-n", "vm.swapusage"))
        if m: peak["swap"] = max(peak["swap"], float(m.group(1)))
        time.sleep(3)


frames = queue.Queue()


def reader():
    while True:
        head = proc.stdout.read(4)
        if len(head) < 4: break
        frames.put(json.loads(proc.stdout.read(struct.unpack("<I", head)[0])))
    frames.put(None)


def send(msg):
    raw = json.dumps(msg).encode()
    proc.stdin.write(struct.pack("<I", len(raw)) + raw); proc.stdin.flush()


def wait(types, secs, text=None):
    end = time.time() + secs
    while True:
        try: m = frames.get(timeout=max(0.1, end - time.time()))
        except queue.Empty: stop(f"sin respuesta en {secs} s"); return None
        if m is None: return None
        if m.get("type") == "tokens" and text is not None:
            if m.get("redo"): text[:] = [m.get("text", "")]
            else: text.append(m.get("text", ""))
        if m.get("type") in types: return m


def ask_lmx(prompt):
    text = []
    send({"type": "generate", "id": "g", "model": a.lmx[0], "variant": a.lmx[1], "turbo": a.turbo, "context": 16384,
          "effort": "high" if a.pensar else "off", "max_tokens": a.max_tokens, "messages": [{"role": "user", "content": prompt}]})
    done = wait({"done", "error"}, 1800, text)
    if not done or done.get("type") != "done": raise RuntimeError(json.dumps(done)[:300])
    st = done.get("stats", {})
    return "".join(text), st.get("tokens", 0), st.get("tok_s", 0)


def ask_url(prompt):
    body = {"model": a.model, "messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": a.max_tokens,
            "chat_template_kwargs": {"enable_thinking": a.pensar}, "stream": False}
    if not a.pensar: body["reasoning_effort"] = "none"
    t0 = time.time()
    req = urllib.request.Request(a.url.rstrip("/") + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=1800))
    n = r.get("usage", {}).get("completion_tokens", 0)
    if r["choices"][0].get("finish_reason") == "length": say("AVISO: respuesta cortada en el límite de", a.max_tokens, "tokens")
    text = r["choices"][0]["message"].get("content") or ""
    if not text:  # some chat templates leave the whole answer in reasoning_content
        text = r["choices"][0]["message"].get("reasoning_content") or ""
        say("AVISO: respuesta solo en reasoning_content, fin:", r["choices"][0].get("finish_reason"))
    return text, n, n / max(time.time() - t0, 0.001)


def tool_probe():
    """Can a coding agent drive it? One request with a tool: does the server answer with a proper tool call."""
    tool = {"type": "function", "function": {"name": "read_file", "description": "Lee un archivo del proyecto",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}
    body = {"model": a.model, "messages": [{"role": "user", "content": "Lee el archivo src/main.c usando la herramienta."}],
            "tools": [tool], "temperature": 0, "max_tokens": 1000, "chat_template_kwargs": {"enable_thinking": False}}
    try:
        req = urllib.request.Request(a.url.rstrip("/") + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        msg = json.load(urllib.request.urlopen(req, timeout=600))["choices"][0]["message"]
        call = (msg.get("tool_calls") or [{}])[0].get("function", {})
        ok = call.get("name") == "read_file" and json.loads(call.get("arguments") or "{}").get("path") == "src/main.c"
        say("herramientas:", "SÍ" if ok else "NO " + json.dumps(msg, ensure_ascii=False)[:200])
    except Exception as e:
        say("herramientas: NO", repr(e)[:200])


def ready():
    for path in ("/health", "/v1/models"):
        try:
            body = urllib.request.urlopen(a.url.rstrip("/") + path, timeout=3).read()
            try: d = json.loads(body)
            except ValueError: return True
            return not (isinstance(d, dict) and d.get("loaded") is False)  # Strata answers 200 while loading
        except urllib.error.HTTPError as e:
            if e.code != 404: return False  # 503 while the model is still loading
        except Exception: pass
    return False


if MAC:
    try: os.mkdir(LOCK)
    except FileExistsError: sys.exit("el cerrojo de GPU está cogido: " + out("/bin/cat", LOCK + "/owner"))
    open(LOCK + "/owner", "w").write("Elegir IA para programar: " + a.name + "\n")
passed, done_n, tokens, secs = 0, 0, 0, 0.0
try:
    if MAC:
        klog = subprocess.Popen(["/usr/bin/log", "stream", "--style", "compact", "--predicate", "processID == 0"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
        threading.Thread(target=watch_kernel, daemon=True).start()
        time.sleep(1)
    err = open(f"{OUT}/{stamp}.motor", "a")
    t0 = time.time()
    if a.lmx:
        engine = os.environ.get("LMX_ENGINE", HOME + "/Desktop/Motores/LocalMaxxer.app/Contents/Resources/engine/lmx-engine")
        models = os.environ.get("LMX_MODELS", HOME + "/Library/Application Support/LocalMaxxer/models")
        proc = subprocess.Popen([engine, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                env=dict(os.environ, LMX_MODELS=models), start_new_session=True)
        threading.Thread(target=reader, daemon=True).start()
    else:
        if ready(): sys.exit("ya hay un servidor en " + a.url + "; ciérralo antes")
        proc = subprocess.Popen(shlex.split(a.cmd), stdout=err, stderr=err, start_new_session=True)
    if MAC: threading.Thread(target=watch_memory, daemon=True).start()
    if a.lmx:
        wait({"hello"}, 30)
        send({"type": "load", "id": "l", "model": a.lmx[0], "variant": a.lmx[1], "context": 16384, "turbo": a.turbo})
        while True:
            state = wait({"model_state", "error"}, 900)
            if state is None or state.get("type") == "error" or state.get("id") == "l": break
        loaded = bool(state and state.get("loaded"))
    else:
        while not ready() and proc.poll() is None and not reason and time.time() - t0 < 900: time.sleep(2)
        loaded = ready()
    if not loaded: stop("el modelo no cargó (mira el .motor)")
    else:
        say(f"cargado en {time.time() - t0:.0f} s")
        if not a.lmx: tool_probe()
        for tid, lang, prompt, test, _ in TASKS:
            if reason: break
            start = time.time()
            try:
                reply, n, tps = (ask_lmx if a.lmx else ask_url)(prompt + "\nResponde solo con un bloque de código, sin explicación.")
            except Exception as e:
                say(tid, "ERROR", repr(e)[:300]); done_n += 1; continue
            spent = time.time() - start
            open(f"{OUT}/{stamp}-{tid}.txt", "w").write(reply)
            ok, why = check(lang, extract(reply), test)
            passed += ok; done_n += 1; tokens += n; secs += spent
            say(tid, "PASA" if ok else "FALLA", f"tokens={n} t/s={tps:.1f} {spent:.0f}s", why)
finally:
    if proc and proc.poll() is None:
        try:
            if a.lmx: send({"type": "shutdown"}); proc.wait(30)
            else: os.killpg(proc.pid, 15); proc.wait(30)
        except Exception:
            try: os.killpg(proc.pid, 9)
            except OSError: pass
    if klog: klog.kill()
    if MAC:
        try: os.remove(LOCK + "/owner"); os.rmdir(LOCK)
        except OSError: pass
line = f"RESUMEN {a.name}: {passed}/{len(TASKS)} pasan (hechas {done_n}), tokens={tokens} segundos={secs:.0f} vram_max={peak['vram']}MB swap_max={peak['swap']:.0f}MB" + (" PARADA: " + "; ".join(reason) if reason else "")
say(line)
open(OUT + "/resumen.txt", "a").write(line + "\n")
sys.exit(1 if reason or done_n < len(TASKS) else 0)
