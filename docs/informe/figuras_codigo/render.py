"""Renderiza extractos de código con resaltado, números de línea reales y una barra con el nombre del archivo."""
import sys
from PIL import Image, ImageDraw, ImageFont
from pygments.lexers import PythonLexer
from pygments.styles import get_style_by_name
from pygments.token import Token

STYLE = get_style_by_name("default")
F = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FB = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
FS = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
ESC = 3
TAM = 15 * ESC
font, fontb = ImageFont.truetype(F, TAM), ImageFont.truetype(FB, TAM)
ftit = ImageFont.truetype(FS, 15 * ESC)
ANCHO_C = font.getbbox("M")[2]
ALTO_L = int(TAM * 1.45)

def color(tt):
    while tt not in STYLE.styles or not STYLE.styles[tt]:
        if tt.parent is None: return "#1f2328", False
        tt = tt.parent
    st = STYLE.style_for_token(tt)
    return ("#" + st["color"]) if st["color"] else "#1f2328", st["bold"]

def render(ruta, tramos, salida, titulo):
    src = open(ruta, encoding="utf-8").read().split("\n")
    filas = []   # (numero o None, texto)
    for k, (a, b) in enumerate(tramos):
        if k: filas.append((None, "…"))
        for n in range(a, b + 1):
            t = src[n - 1]
            if len(t) > 100 and "  # " in t:        # comentario final largo: se quita para que la figura sea legible
                t = t[:t.index("  # ")].rstrip()
            filas.append((n, t))
    sangria = min(len(t) - len(t.lstrip()) for n, t in filas if n and t.strip())
    filas = [(n, t[sangria:] if n else t) for n, t in filas]
    ancho_txt = max(len(t) for _, t in filas)
    gut = 5 * ANCHO_C
    pad = 18 * ESC
    barra = 44 * ESC
    W = pad + gut + pad // 2 + ancho_txt * ANCHO_C + pad
    H = barra + pad // 2 + ALTO_L * len(filas) + pad // 2
    im = Image.new("RGB", (W, H), "#ffffff")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, barra], fill="#0b4a8f")
    d.text((pad, barra // 2), titulo, font=ftit, fill="#ffffff", anchor="lm")
    d.rectangle([0, barra, pad + gut, H], fill="#f2f4f7")
    lex = PythonLexer()
    y = barra + pad // 2
    for n, t in filas:
        if n is None:
            d.text((pad + gut + pad // 2, y), t, font=font, fill="#98a2b3"); y += ALTO_L; continue
        d.text((pad + gut - ANCHO_C // 2, y), str(n), font=font, fill="#98a2b3", anchor="ra")
        x = pad + gut + pad // 2
        for tt, val in lex.get_tokens(t):
            val = val.rstrip("\n")
            if not val: continue
            c, b = color(tt)
            d.text((x, y), val, font=fontb if b else font, fill=c)
            x += ANCHO_C * len(val)
        y += ALTO_L
    d.rectangle([0, 0, W - 1, H - 1], outline="#d0d5dd", width=ESC)
    im.save(salida, dpi=(300, 300))
    print(salida, im.size)

if __name__ == "__main__":
    R = "/home/claude/repo/src/gpi/"
    render(R + "avisos.py", [(147, 168)], "codigo_avisos.png", "src/gpi/avisos.py · avisar(): decide y envía los avisos escalonados")
    render(R + "carga.py", [(138, 157), (160, 161)], "codigo_carga.png", "src/gpi/carga.py · Cargador._hitos(): crea los hitos sin duplicarlos")
    render(R + "usuarios.py", [(19, 20), (57, 58), (61, 68), (77, 84)], "codigo_usuarios.png", "src/gpi/usuarios.py · claves derivadas y verificación en tiempo constante")
