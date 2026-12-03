"""Generador de códigos QR en Python puro (sin librerías externas).

Soporta modo byte, corrección de errores nivel M y versiones 1 a 10
(hasta 213 bytes), suficiente para un enlace corto de pase.
La función principal es svg_qr(texto), que devuelve un <svg> listo para
incrustar en HTML.
"""

# (bytes de corrección por bloque, [(cantidad de bloques, bytes de datos por bloque), ...])
BLOQUES_M = {
    1: (10, [(1, 16)]),
    2: (16, [(1, 28)]),
    3: (26, [(1, 44)]),
    4: (18, [(2, 32)]),
    5: (24, [(2, 43)]),
    6: (16, [(4, 27)]),
    7: (18, [(4, 31)]),
    8: (22, [(2, 38), (2, 39)]),
    9: (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}
ALINEACION = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50],
}

# Tablas de logaritmos de GF(256) con polinomio 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _generador(grado):
    poli = [1]
    for i in range(grado):
        siguiente = [0] * (len(poli) + 1)
        for j, coef in enumerate(poli):
            siguiente[j] ^= coef
            siguiente[j + 1] ^= _mul(coef, _EXP[i])
        poli = siguiente
    return poli


def _correccion(datos, n_ecc):
    gen = _generador(n_ecc)
    resto = list(datos) + [0] * n_ecc
    for i in range(len(datos)):
        coef = resto[i]
        if coef:
            for j in range(1, len(gen)):
                resto[i + j] ^= _mul(gen[j], coef)
    return resto[len(datos):]


def _capacidad_datos(version):
    n_ecc, grupos = BLOQUES_M[version]
    return sum(n * d for n, d in grupos)


def _codewords(datos, version):
    """Devuelve la secuencia final de codewords (datos + corrección entrelazados)."""
    capacidad = _capacidad_datos(version)
    bits = []

    def poner(valor, cantidad):
        for i in range(cantidad - 1, -1, -1):
            bits.append((valor >> i) & 1)

    poner(0b0100, 4)  # modo byte
    poner(len(datos), 8 if version <= 9 else 16)
    for byte in datos:
        poner(byte, 8)
    poner(0, min(4, capacidad * 8 - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    palabras = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    relleno = [0xEC, 0x11]
    i = 0
    while len(palabras) < capacidad:
        palabras.append(relleno[i % 2])
        i += 1

    n_ecc, grupos = BLOQUES_M[version]
    bloques, ecc = [], []
    pos = 0
    for cantidad, tam in grupos:
        for _ in range(cantidad):
            bloque = palabras[pos:pos + tam]
            pos += tam
            bloques.append(bloque)
            ecc.append(_correccion(bloque, n_ecc))
    salida = []
    for i in range(max(len(b) for b in bloques)):
        for b in bloques:
            if i < len(b):
                salida.append(b[i])
    for i in range(n_ecc):
        for e in ecc:
            salida.append(e[i])
    return salida


def _bch(valor, generador, bits_datos, bits_total):
    resto = valor << (bits_total - bits_datos)
    for i in range(bits_total - 1, bits_total - bits_datos - 1, -1):
        if (resto >> i) & 1:
            resto ^= generador << (i - (bits_total - bits_datos))
    return (valor << (bits_total - bits_datos)) | resto


def _formato(mascara):
    # Nivel M = 00
    datos = (0b00 << 3) | mascara
    return _bch(datos, 0b10100110111, 5, 15) ^ 0b101010000010010


def _version_info(version):
    return _bch(version, 0b1111100100101, 6, 18)


def _matriz_base(version):
    tam = 17 + 4 * version
    modulos = [[False] * tam for _ in range(tam)]
    reservado = [[False] * tam for _ in range(tam)]

    def poner(x, y, valor):
        modulos[y][x] = valor
        reservado[y][x] = True

    # Patrones de búsqueda con separadores
    for cx, cy in ((0, 0), (tam - 7, 0), (0, tam - 7)):
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                x, y = cx + dx, cy + dy
                if 0 <= x < tam and 0 <= y < tam:
                    en_marco = 0 <= dx <= 6 and 0 <= dy <= 6
                    borde = dx in (0, 6) or dy in (0, 6)
                    centro = 2 <= dx <= 4 and 2 <= dy <= 4
                    poner(x, y, en_marco and (borde or centro))
    # Alineación
    posiciones = ALINEACION[version]
    for cy in posiciones:
        for cx in posiciones:
            if reservado[cy][cx]:
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    poner(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
    # Temporización
    for i in range(8, tam - 8):
        poner(6, i, i % 2 == 0)
        poner(i, 6, i % 2 == 0)
    # Módulo oscuro
    poner(8, tam - 8, True)
    # Reserva de áreas de formato
    for i in range(9):
        if not reservado[8][i]:
            poner(i, 8, False)
        if not reservado[i][8]:
            poner(8, i, False)
    for i in range(8):
        poner(tam - 1 - i, 8, False)
        if i < 7:
            poner(8, tam - 1 - i, False)
    # Información de versión
    if version >= 7:
        info = _version_info(version)
        for i in range(18):
            bit = (info >> i) & 1 == 1
            a, b = tam - 11 + i % 3, i // 3
            poner(a, b, bit)
            poner(b, a, bit)
    return modulos, reservado


def _colocar_datos(modulos, reservado, palabras):
    tam = len(modulos)
    bits = []
    for p in palabras:
        for i in range(7, -1, -1):
            bits.append((p >> i) & 1 == 1)
    indice = 0
    x = tam - 1
    subiendo = True
    while x > 0:
        if x == 6:
            x -= 1
        filas = range(tam - 1, -1, -1) if subiendo else range(tam)
        for y in filas:
            for dx in (0, 1):
                xx = x - dx
                if not reservado[y][xx]:
                    modulos[y][xx] = bits[indice] if indice < len(bits) else False
                    indice += 1
        subiendo = not subiendo
        x -= 2


_MASCARAS = [
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: (x * y) % 2 + (x * y) % 3 == 0,
    lambda x, y: ((x * y) % 2 + (x * y) % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + (x * y) % 3) % 2 == 0,
]


def _poner_formato(modulos, mascara):
    tam = len(modulos)
    f = _formato(mascara)
    bit = lambda i: (f >> i) & 1 == 1
    for i in range(6):
        modulos[i][8] = bit(i)
    modulos[7][8] = bit(6)
    modulos[8][8] = bit(7)
    modulos[8][7] = bit(8)
    for i in range(9, 15):
        modulos[8][14 - i] = bit(i)
    for i in range(8):
        modulos[8][tam - 1 - i] = bit(i)
    for i in range(8, 15):
        modulos[tam - 15 + i][8] = bit(i)
    modulos[tam - 8][8] = True


def _penalizacion(m):
    tam = len(m)
    total = 0
    for lineas in (m, [list(c) for c in zip(*m)]):
        for fila in lineas:
            racha = 1
            for i in range(1, tam):
                if fila[i] == fila[i - 1]:
                    racha += 1
                    continue
                if racha >= 5:
                    total += racha - 2
                racha = 1
            if racha >= 5:
                total += racha - 2
    for y in range(tam - 1):
        for x in range(tam - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                total += 3
    patron = [True, False, True, True, True, False, True, False, False, False, False]
    inverso = patron[::-1]
    for lineas in (m, [list(c) for c in zip(*m)]):
        for fila in lineas:
            for i in range(tam - 10):
                tramo = fila[i:i + 11]
                if tramo == patron or tramo == inverso:
                    total += 40
    oscuros = sum(sum(f) for f in m)
    total += (abs(oscuros * 20 - tam * tam * 10) // (tam * tam)) * 10
    return total


def matriz_qr(texto):
    """Devuelve la matriz (lista de listas de bool) del QR para el texto."""
    datos = texto.encode("utf-8")
    version = None
    for v in range(1, 11):
        extra = 2 if v <= 9 else 3
        if len(datos) + extra <= _capacidad_datos(v):
            version = v
            break
    if version is None:
        raise ValueError("El texto es demasiado largo para el QR (máx. 213 bytes).")
    palabras = _codewords(datos, version)
    base, reservado = _matriz_base(version)
    _colocar_datos(base, reservado, palabras)
    tam = len(base)
    mejor, mejor_pen = None, None
    for n, regla in enumerate(_MASCARAS):
        m = [fila[:] for fila in base]
        for y in range(tam):
            for x in range(tam):
                if not reservado[y][x] and regla(x, y):
                    m[y][x] = not m[y][x]
        _poner_formato(m, n)
        pen = _penalizacion(m)
        if mejor_pen is None or pen < mejor_pen:
            mejor, mejor_pen = m, pen
    return mejor


def svg_qr(texto, borde=4, color="#0b1020", fondo="#ffffff", etiqueta="Código QR del pase"):
    m = matriz_qr(texto)
    tam = len(m)
    total = tam + borde * 2
    trazos = []
    for y, fila in enumerate(m):
        x = 0
        while x < tam:
            if fila[x]:
                inicio = x
                while x < tam and fila[x]:
                    x += 1
                trazos.append("M%d %dh%dv1h-%dz" % (inicio + borde, y + borde, x - inicio, x - inicio))
            else:
                x += 1
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" role="img" '
        'aria-label="%s" shape-rendering="crispEdges">'
        '<rect width="100%%" height="100%%" fill="%s"/><path d="%s" fill="%s"/></svg>'
        % (total, total, etiqueta, fondo, "".join(trazos), color)
    )
