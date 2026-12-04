from flask import (
    Flask, render_template, request, redirect, url_for, abort, jsonify,
    session, flash, Response, send_from_directory, make_response,
)
from markupsafe import Markup
from werkzeug.middleware.proxy_fix import ProxyFix
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from bson import ObjectId
from datetime import datetime, timedelta
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import os
import re
import secrets
import time

from qr import svg_qr

# Los pases guardan fechas con la hora local de la tienda (Cancún), no la del servidor.
os.environ.setdefault("TZ", "America/Cancun")
if hasattr(time, "tzset"):
    time.tzset()

app = Flask(__name__)
if os.environ.get("RENDER"):
    # Render trabaja detrás de un proxy HTTPS: así los enlaces del QR salen con https://
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# Clave para firmar las sesiones (login y carrito). Definela en Render.
clave = os.environ.get("SECRET_KEY")
if not clave:
    if os.environ.get("RENDER"):
        raise RuntimeError("Configura SECRET_KEY en Render.")
    clave = "clave-solo-para-desarrollo-local"
app.config.update(
    SECRET_KEY=clave,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")),
)

# Lee la variable de entorno desde Render
mongo_uri = os.environ.get("MONGO_URI") 

if not mongo_uri:
    if os.environ.get("RENDER"):
        raise RuntimeError("Configura MONGO_URI en Render.")
    # Solo usa la base de datos local si NO estamos en Render y NO hay MONGO_URI definida
    mongo_uri = "mongodb://127.0.0.1:27017/"

cliente = MongoClient(mongo_uri, serverSelectionTimeoutMS=10000)
base_datos = cliente["componentes"]
articulos = base_datos["articulos"]
usuarios = base_datos["usuarios"]
pedidos = base_datos["pedidos"]
validaciones = base_datos["validaciones"]

NOMBRE_TIENDA = os.environ.get("NOMBRE_TIENDA", "Glitch")
ENVIO_COSTO = 129.0
ENVIO_GRATIS_DESDE = 2000.0
VIGENCIA_MINUTOS = int(os.environ.get("VIGENCIA_MINUTOS", "5"))  # la reserva dura 5 minutos
ESTADOS_PASE = ("ACTIVO", "UTILIZADO", "VENCIDO", "CANCELADO")

def leer_formulario(datos=None):
    if datos is None:
        datos = request.form
    campos = ("nombre", "categoria", "estado")
    if any(not isinstance(datos.get(c, ""), str) for c in campos):
        abort(400, description="Los campos deben contener texto.")
    nombre = datos.get("nombre", "").strip()
    categoria = datos.get("categoria", "").strip()
    estado = datos.get("estado", "").strip()
    if not nombre or not categoria or not estado:
        abort(400, description="Completa nombre, categoría y estado.")
    if len(nombre) > 80 or len(categoria) > 20:
        abort(400, description="Máximo: nombre 80 y categoría 20.")
    if estado not in ["Disponible", "Agotado"]:
        abort(400, description="Selecciona un estado válido.")
    resultado = {"nombre": nombre, "categoria": categoria, "estado": estado}

    # Campos opcionales de la tienda (solo se guardan si vienen en la petición)
    if "precio" in datos:
        bruto = datos.get("precio")
        if isinstance(bruto, bool) or not isinstance(bruto, (str, int, float)):
            abort(400, description="El precio debe ser un número.")
        try:
            precio = float(str(bruto).strip().replace(",", "") or 0)
        except ValueError:
            abort(400, description="El precio debe ser un número.")
        if not 0 <= precio <= 1_000_000:
            abort(400, description="El precio debe estar entre 0 y 1,000,000.")
        resultado["precio"] = round(precio, 2)
    if "descripcion" in datos:
        descripcion = datos.get("descripcion")
        if not isinstance(descripcion, str) or len(descripcion.strip()) > 400:
            abort(400, description="La descripción admite hasta 400 caracteres.")
        resultado["descripcion"] = descripcion.strip()
    if "imagen" in datos:
        imagen = datos.get("imagen")
        if not isinstance(imagen, str) or len(imagen.strip()) > 300:
            abort(400, description="La URL de imagen es demasiado larga.")
        imagen = imagen.strip()
        if imagen and not re.match(r"^https?://", imagen, re.I):
            abort(400, description="La imagen debe ser una URL http(s).")
        resultado["imagen"] = imagen
    return resultado

def buscar_articulo(id):
    if not ObjectId.is_valid(id):
        abort(404, description="La clave del producto no es válida.")
    articulo = articulos.find_one({"_id": ObjectId(id)})
    if articulo is None:
        abort(404, description="Este producto ya no existe.")
    return articulo

# ---------------------------------------------------------------------------
# Sesión, seguridad y utilidades de la tienda
# ---------------------------------------------------------------------------
def usuario_actual():
    if "usuario_id" not in session:
        return None
    return {
        "id": session["usuario_id"],
        "nombre": session.get("usuario_nombre", ""),
        "rol": session.get("usuario_rol", "cliente"),
    }

def login_requerido(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if not usuario_actual():
            flash("Inicia sesión para continuar.", "warning")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return vista(*args, **kwargs)
    return envoltura

def admin_requerido(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        usuario = usuario_actual()
        if not usuario:
            flash("Inicia sesión como administrador.", "warning")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        if usuario["rol"] != "admin":
            abort(403, description="Solo el administrador puede gestionar productos.")
        return vista(*args, **kwargs)
    return envoltura

def token_csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]

@app.before_request
def verificar_csrf():
    # La API REST (JSON) queda fuera; los formularios web deben traer token.
    if request.method == "POST" and not request.path.startswith("/api/"):
        enviado = request.form.get("csrf", "")
        if not enviado or not secrets.compare_digest(enviado, session.get("csrf", "")):
            abort(400, description="La sesión del formulario expiró. Recarga la página e inténtalo de nuevo.")

@app.context_processor
def inyectar_globales():
    carrito = session.get("carrito", {})
    return {
        "csrf_token": token_csrf,
        "usuario": usuario_actual(),
        "carrito_total": sum(carrito.values()) if isinstance(carrito, dict) else 0,
        "envio_gratis": ENVIO_GRATIS_DESDE,
        "tienda": NOMBRE_TIENDA,
    }

@app.template_filter("dinero")
def filtro_dinero(valor):
    try:
        return "${:,.2f}".format(float(valor))
    except (TypeError, ValueError):
        return "$0.00"

def precio_de(articulo):
    try:
        return float(articulo.get("precio", 0) or 0)
    except (TypeError, ValueError):
        return 0.0

def destino_seguro(destino):
    # Evita redirecciones abiertas: solo rutas internas.
    if destino and destino.startswith("/") and not destino.startswith("//") and "\\" not in destino:
        return destino
    return url_for("inicio")

# ---------------------------------------------------------------------------
# Tienda: inicio, productos, detalle, información
# ---------------------------------------------------------------------------
@app.route("/")
def inicio():
    destacados = list(articulos.find({"estado": "Disponible"}).sort("nombre", 1).limit(8))
    categorias = sorted(c for c in articulos.distinct("categoria") if c)
    total = articulos.count_documents({})
    return render_template(
        "index.html", destacados=destacados, categorias=categorias, total=total
    )

@app.route("/productos")
def productos():
    q = request.args.get("q", "").strip()[:60]
    categoria = request.args.get("categoria", "").strip()[:20]
    orden = request.args.get("orden", "nombre")
    filtro = {}
    if q:
        filtro["nombre"] = {"$regex": re.escape(q), "$options": "i"}
    if categoria:
        filtro["categoria"] = categoria
    criterios = {
        "nombre": ("nombre", 1),
        "precio_asc": ("precio", 1),
        "precio_desc": ("precio", -1),
    }
    campo, sentido = criterios.get(orden, criterios["nombre"])
    lista = list(articulos.find(filtro).sort(campo, sentido))
    categorias = sorted(c for c in articulos.distinct("categoria") if c)
    return render_template(
        "productos.html", articulos=lista, categorias=categorias,
        q=q, categoria=categoria, orden=orden,
    )

@app.route("/producto/<id>")
def producto(id):
    articulo = buscar_articulo(id)
    relacionados = list(
        articulos.find({"categoria": articulo["categoria"], "_id": {"$ne": articulo["_id"]}}).limit(4)
    )
    return render_template("producto.html", articulo=articulo, relacionados=relacionados)

@app.route("/informacion")
def informacion():
    return render_template("informacion.html", envio_gratis=ENVIO_GRATIS_DESDE, envio_costo=ENVIO_COSTO)

# ---------------------------------------------------------------------------
# Cuentas: registro, inicio y cierre de sesión
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

def iniciar_sesion(u):
    siguiente_carrito = session.get("carrito", {})
    session.clear()
    session["carrito"] = siguiente_carrito
    session["usuario_id"] = str(u["_id"])
    session["usuario_nombre"] = u["nombre"]
    session["usuario_rol"] = u.get("rol", "cliente")

@app.route("/registro", methods=["GET", "POST"])
def registro():
    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        email = request.form.get("email", "").strip().lower()
        clave1 = request.form.get("password", "")
        clave2 = request.form.get("password2", "")
        error = None
        if not nombre or len(nombre) > 60:
            error = "Escribe tu nombre (máximo 60 caracteres)."
        elif not EMAIL_RE.match(email) or len(email) > 120:
            error = "Escribe un correo válido."
        elif len(clave1) < 8:
            error = "La contraseña debe tener al menos 8 caracteres."
        elif clave1 != clave2:
            error = "Las contraseñas no coinciden."
        elif usuarios.find_one({"email": email}):
            error = "Ya existe una cuenta con ese correo."
        if error:
            flash(error, "danger")
            return render_template("registro.html", nombre=nombre, email=email), 400
        admin_email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        # El primer usuario registrado (o ADMIN_EMAIL) administra el catálogo.
        es_admin = usuarios.count_documents({}) == 0 or (admin_email and email == admin_email)
        nuevo = {
            "nombre": nombre, "email": email,
            "password": generate_password_hash(clave1),
            "rol": "admin" if es_admin else "cliente",
            "creado": datetime.now(),
        }
        nuevo["_id"] = usuarios.insert_one(nuevo).inserted_id
        iniciar_sesion(nuevo)
        flash("¡Cuenta creada! Bienvenido, %s." % nombre, "success")
        return redirect(url_for("inicio"))
    return render_template("registro.html", nombre="", email="")

@app.route("/login", methods=["GET", "POST"])
def login():
    siguiente = request.values.get("next", "")
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        clave1 = request.form.get("password", "")
        u = usuarios.find_one({"email": email})
        if not u or not check_password_hash(u["password"], clave1):
            flash("Correo o contraseña incorrectos.", "danger")
            return render_template("login.html", email=email, siguiente=siguiente), 401
        iniciar_sesion(u)
        flash("Sesión iniciada. ¡Hola, %s!" % u["nombre"], "success")
        return redirect(destino_seguro(siguiente))
    return render_template("login.html", email="", siguiente=siguiente)

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Cerraste sesión.", "info")
    return redirect(url_for("inicio"))

# ---------------------------------------------------------------------------
# Carrito (guardado en la sesión del navegador)
# ---------------------------------------------------------------------------
def detalle_carrito():
    """Devuelve (lineas, subtotal, envio, total) con datos frescos de la BD."""
    bruto = session.get("carrito", {})
    lineas, subtotal = [], 0.0
    for id, cantidad in list(bruto.items()):
        if not ObjectId.is_valid(id):
            continue
        art = articulos.find_one({"_id": ObjectId(id)})
        if art is None:
            continue
        precio = precio_de(art)
        importe = round(precio * cantidad, 2)
        subtotal += importe
        lineas.append({
            "articulo": art, "id": id, "cantidad": cantidad,
            "precio": precio, "importe": importe,
            "disponible": art.get("estado") == "Disponible" and precio > 0,
        })
    subtotal = round(subtotal, 2)
    envio = 0.0 if (not lineas or subtotal >= ENVIO_GRATIS_DESDE) else ENVIO_COSTO
    return lineas, subtotal, envio, round(subtotal + envio, 2)

@app.route("/carrito")
def carrito():
    lineas, subtotal, envio, total = detalle_carrito()
    hay_no_disponibles = any(not l["disponible"] for l in lineas)
    return render_template(
        "carrito.html", lineas=lineas, subtotal=subtotal, envio=envio, total=total,
        faltante=max(0, ENVIO_GRATIS_DESDE - subtotal), gratis_desde=ENVIO_GRATIS_DESDE,
        hay_no_disponibles=hay_no_disponibles,
    )

@app.route("/carrito/agregar/<id>", methods=["POST"])
def carrito_agregar(id):
    art = buscar_articulo(id)
    if art.get("estado") != "Disponible" or precio_de(art) <= 0:
        flash("Este producto no está disponible para compra.", "warning")
        return redirect(destino_seguro(request.form.get("volver", "")) if request.form.get("volver") else url_for("productos"))
    try:
        cantidad = max(1, min(int(request.form.get("cantidad", 1)), 10))
    except ValueError:
        cantidad = 1
    carrito_s = dict(session.get("carrito", {}))
    carrito_s[id] = min(carrito_s.get(id, 0) + cantidad, 10)
    session["carrito"] = carrito_s
    flash("«%s» se agregó al carrito." % art["nombre"], "success")
    if request.form.get("ir") == "carrito":
        return redirect(url_for("carrito"))
    return redirect(destino_seguro(request.form.get("volver", "")) if request.form.get("volver") else url_for("productos"))

@app.route("/carrito/actualizar/<id>", methods=["POST"])
def carrito_actualizar(id):
    carrito_s = dict(session.get("carrito", {}))
    if id in carrito_s:
        try:
            cantidad = int(request.form.get("cantidad", 1))
        except ValueError:
            cantidad = 1
        if cantidad <= 0:
            carrito_s.pop(id)
        else:
            carrito_s[id] = min(cantidad, 10)
        session["carrito"] = carrito_s
    return redirect(url_for("carrito"))

@app.route("/carrito/quitar/<id>", methods=["POST"])
def carrito_quitar(id):
    carrito_s = dict(session.get("carrito", {}))
    carrito_s.pop(id, None)
    session["carrito"] = carrito_s
    return redirect(url_for("carrito"))

@app.route("/carrito/vaciar", methods=["POST"])
def carrito_vaciar():
    session["carrito"] = {}
    return redirect(url_for("carrito"))

# ---------------------------------------------------------------------------
# Pagos (simulados: no se procesa ni se guarda ningún dato real de tarjeta)
# ---------------------------------------------------------------------------
def luhn_valido(numero):
    digitos = [int(d) for d in numero][::-1]
    suma = sum(digitos[0::2]) + sum(sum(divmod(d * 2, 10)) for d in digitos[1::2])
    return suma % 10 == 0

def validar_pago(form):
    datos = {
        "nombre": form.get("nombre", "").strip(),
        "telefono": re.sub(r"[\s-]", "", form.get("telefono", "")),
        "direccion": form.get("direccion", "").strip(),
        "ciudad": form.get("ciudad", "").strip(),
        "cp": form.get("cp", "").strip(),
        "metodo": form.get("metodo", ""),
    }
    if not datos["nombre"] or not datos["direccion"] or not datos["ciudad"]:
        return datos, "Completa nombre, dirección y ciudad de envío."
    if len(datos["nombre"]) > 80 or len(datos["direccion"]) > 150 or len(datos["ciudad"]) > 60:
        return datos, "Alguno de los datos de envío es demasiado largo."
    if not re.fullmatch(r"\d{5}", datos["cp"]):
        return datos, "El código postal debe tener 5 dígitos."
    if not re.fullmatch(r"\d{10}", datos["telefono"]):
        return datos, "El teléfono debe tener 10 dígitos."
    if datos["metodo"] not in ("tarjeta", "transferencia", "oxxo"):
        return datos, "Elige un método de pago."
    if datos["metodo"] == "tarjeta":
        numero = re.sub(r"\s", "", form.get("tarjeta", ""))
        if not re.fullmatch(r"\d{13,19}", numero) or not luhn_valido(numero):
            return datos, "El número de tarjeta no es válido."
        m = re.fullmatch(r"(\d{2})\s*/\s*(\d{2})", form.get("vence", "").strip())
        hoy = datetime.now()
        if not m or not 1 <= int(m.group(1)) <= 12 or (2000 + int(m.group(2)), int(m.group(1))) < (hoy.year, hoy.month):
            return datos, "La fecha de vencimiento no es válida (MM/AA)."
        if not re.fullmatch(r"\d{3,4}", form.get("cvv", "")):
            return datos, "El CVV debe tener 3 o 4 dígitos."
        if not form.get("titular", "").strip():
            return datos, "Escribe el nombre del titular."
        datos["tarjeta_ultimos4"] = numero[-4:]
    return datos, None

@app.route("/pago", methods=["GET", "POST"])
@login_requerido
def pago():
    lineas, subtotal, envio, total = detalle_carrito()
    if not lineas:
        flash("Tu carrito está vacío.", "info")
        return redirect(url_for("productos"))
    if any(not l["disponible"] for l in lineas):
        flash("Quita del carrito los productos no disponibles para continuar.", "warning")
        return redirect(url_for("carrito"))
    form = request.form if request.method == "POST" else {}
    if request.method == "POST":
        datos, error = validar_pago(request.form)
        if error:
            flash(error, "danger")
            return render_template(
                "pago.html", lineas=lineas, subtotal=subtotal, envio=envio,
                total=total, form=request.form,
            ), 400
        ahora = datetime.now()
        folio = nuevo_folio()
        pedido = {
            "usuario_id": session["usuario_id"],
            "fecha": ahora,
            "items": [
                {"id": l["id"], "nombre": l["articulo"]["nombre"],
                 "precio": l["precio"], "cantidad": l["cantidad"]}
                for l in lineas
            ],
            "subtotal": subtotal, "envio": envio, "total": total,
            "envio_a": {k: datos[k] for k in ("nombre", "telefono", "direccion", "ciudad", "cp")},
            "metodo": datos["metodo"],
            "pago_estado": "Pagado" if datos["metodo"] == "tarjeta" else "Pendiente de pago",
            "referencia": folio,
        }
        pedido.update(campos_pase(folio, ahora))
        if "tarjeta_ultimos4" in datos:
            pedido["tarjeta_ultimos4"] = datos["tarjeta_ultimos4"]
        pedido_id = pedidos.insert_one(pedido).inserted_id
        session["carrito"] = {}
        return redirect(url_for("pedido", id=str(pedido_id)))
    return render_template(
        "pago.html", lineas=lineas, subtotal=subtotal, envio=envio, total=total, form=form,
    )

def buscar_pedido(id):
    if not ObjectId.is_valid(id):
        abort(404, description="El pedido no es válido.")
    p = pedidos.find_one({"_id": ObjectId(id)})
    usuario = usuario_actual()
    # Un cliente solo ve sus pedidos; el admin ve todos.
    if p is None or not usuario or (p["usuario_id"] != usuario["id"] and usuario["rol"] != "admin"):
        abort(404, description="No encontramos ese pedido.")
    return p

@app.route("/pedido/<id>")
@login_requerido
def pedido(id):
    p = cargar_pase(buscar_pedido(id))
    return render_template("pedido.html", pedido=p, url_pase=url_pase(p["token_qr"]))

@app.route("/mis-pedidos")
@login_requerido
def mis_pedidos():
    vencer_pases()
    lista = [asegurar_pase(p) for p in pedidos.find({"usuario_id": session["usuario_id"]}).sort("fecha", -1)]
    return render_template("pedidos.html", pedidos=lista)

@app.route("/pedido/<id>/cancelar", methods=["POST"])
@login_requerido
def cancelar_pedido(id):
    p = cargar_pase(buscar_pedido(id))  # solo el dueño o el admin llegan aquí
    quien = usuario_actual()["nombre"]
    ahora = datetime.now()
    resultado = pedidos.update_one(
        {"_id": p["_id"], "estado": "ACTIVO"},
        {"$set": {"estado": "CANCELADO", "cancelado_en": ahora},
         "$push": {"historial": {"estado": "CANCELADO", "fecha": ahora, "por": quien}}},
    )
    if resultado.modified_count == 1:
        flash("El pase %s fue cancelado." % p["folio_publico"], "info")
    else:
        flash("Solo se pueden cancelar pases ACTIVOS.", "warning")
    return redirect(url_for("pedido", id=str(p["_id"])))

# ---------------------------------------------------------------------------
# Panel de administración: CRUD de productos (mismas rutas de siempre)
# ---------------------------------------------------------------------------
@app.route("/admin")
@admin_requerido
def admin():
    lista = list(articulos.find().sort("nombre", 1))
    return render_template("admin.html", articulos=lista)

@app.route("/agregar", methods=["POST"])
@admin_requerido
def agregar():
    datos = leer_formulario()
    articulos.insert_one(datos)
    flash("Producto agregado.", "success")
    return redirect(url_for("admin"))

@app.route("/editar/<id>", methods=["GET", "POST"])
@admin_requerido
def editar(id):
    articulo = buscar_articulo(id)
    if request.method == "POST":
        datos = leer_formulario()
        articulos.update_one({"_id": articulo["_id"]}, {"$set": datos})
        flash("Cambios guardados.", "success")
        return redirect(url_for("admin"))
    return render_template("editar.html", articulo=articulo)

@app.route("/eliminar/<id>", methods=["POST"])
@admin_requerido
def eliminar(id):
    articulo = buscar_articulo(id)
    articulos.delete_one({"_id": articulo["_id"]})
    flash("Producto eliminado.", "info")
    return redirect(url_for("admin"))

EJEMPLOS = [
    # CPU
    ("AMD Ryzen 7 7800X3D", "CPU", 8499, "8 núcleos y 96 MB de caché 3D V-Cache. Ideal para gaming de alto rendimiento."),
    ("AMD Ryzen 5 7600X", "CPU", 4699, "6 núcleos a hasta 5.3 GHz en socket AM5. Excelente para gaming y trabajo diario."),
    ("AMD Ryzen 9 7950X", "CPU", 11999, "16 núcleos y 32 hilos para edición, render y multitarea extrema."),
    ("Intel Core i5-14600K", "CPU", 6299, "14 núcleos (6P + 8E) con desbloqueo para overclock. Gran equilibrio precio-rendimiento."),
    ("Intel Core i7-14700K", "CPU", 9399, "20 núcleos y hasta 5.6 GHz. Potencia para jugar y crear contenido."),
    ("Intel Core i3-12100F", "CPU", 1799, "4 núcleos, socket LGA1700. La opción económica para armar tu primera PC."),
    # GPU
    ("NVIDIA GeForce RTX 4060", "GPU", 7499, "8 GB GDDR6, DLSS 3 y bajo consumo para 1080p a máxima calidad."),
    ("NVIDIA GeForce RTX 4070 Super", "GPU", 15999, "12 GB GDDR6X, DLSS 3 y ray tracing para 1440p fluido."),
    ("NVIDIA GeForce RTX 4080 Super", "GPU", 24999, "16 GB GDDR6X para 4K con trazado de rayos."),
    ("AMD Radeon RX 7600", "GPU", 5499, "8 GB GDDR6 con RDNA 3. Muy buena relación precio-rendimiento en 1080p."),
    ("AMD Radeon RX 7800 XT", "GPU", 12499, "16 GB GDDR6 y arquitectura RDNA 3. Excelente en 1440p."),
    ("AMD Radeon RX 7900 XTX", "GPU", 21999, "24 GB GDDR6 para jugar en 4K sin concesiones."),
    # RAM
    ("Corsair Vengeance 16GB DDR4", "RAM", 899, "Kit 2x8 GB a 3200 MHz, compatible con la mayoría de plataformas."),
    ("Kingston Fury Beast 32GB DDR4", "RAM", 1399, "Kit 2x16 GB a 3600 MHz con perfil XMP."),
    ("Kingston Fury Beast 32GB DDR5", "RAM", 2399, "Kit 2x16 GB a 6000 MHz con perfil XMP 3.0."),
    ("G.Skill Trident Z5 RGB 32GB DDR5", "RAM", 2999, "Kit 2x16 GB a 6400 MHz con iluminación RGB."),
    ("Crucial 64GB DDR5 5600", "RAM", 4399, "Kit 2x32 GB para estaciones de trabajo y edición pesada."),
    # SSD
    ("WD Blue SN580 500GB", "SSD", 899, "NVMe PCIe 4.0 económico para sistema y aplicaciones."),
    ("Kingston NV2 1TB", "SSD", 1199, "NVMe PCIe 4.0 con hasta 3,500 MB/s de lectura."),
    ("Samsung 980 Pro 1TB NVMe", "SSD", 2299, "PCIe 4.0 con lecturas de hasta 7,000 MB/s."),
    ("Samsung 990 Pro 2TB NVMe", "SSD", 4499, "PCIe 4.0 de alto rendimiento para juegos y trabajo profesional."),
    ("Crucial MX500 1TB SATA", "SSD", 1399, "SSD SATA fiable para renovar equipos antiguos."),
    # Motherboard
    ("ASUS TUF B650-PLUS WiFi", "Motherboard", 4399, "Socket AM5, DDR5, WiFi 6 y PCIe 5.0."),
    ("MSI MAG B760 Tomahawk WiFi", "Motherboard", 4199, "Socket LGA1700, DDR5, WiFi 6E y gran disipación VRM."),
    ("Gigabyte B550 Aorus Elite", "Motherboard", 2699, "Socket AM4, DDR4 y PCIe 4.0. Ideal para actualizar un Ryzen 5000."),
    ("ASUS ROG Strix Z790-E", "Motherboard", 8999, "Placa premium LGA1700 con DDR5, WiFi 6E y PCIe 5.0."),
    # Fuente
    ("EVGA 600 W1 600W", "Fuente", 899, "80 Plus White para equipos de gama básica."),
    ("Corsair CX650M 650W", "Fuente", 1499, "80 Plus Bronze semimodular para equipos de gama media."),
    ("Corsair RM850e 850W", "Fuente", 2699, "80 Plus Gold, modular y silenciosa. Compatible con ATX 3.0."),
    ("Seasonic Focus GX-1000 1000W", "Fuente", 3999, "80 Plus Gold totalmente modular para configuraciones de alto consumo."),
    # Gabinete
    ("NZXT H5 Flow", "Gabinete", 1799, "Torre media con excelente flujo de aire y gestión de cables."),
    ("Cooler Master MasterBox Q300L", "Gabinete", 999, "Micro-ATX compacto con filtros de polvo magnéticos."),
    ("Lian Li Lancool 216", "Gabinete", 2599, "Torre con dos ventiladores de 160 mm y panel de vidrio templado."),
    ("Corsair 4000D Airflow", "Gabinete", 2299, "Torre media con frente perforado para máxima ventilación."),
]

@app.route("/admin/ejemplos", methods=["POST"])
@admin_requerido
def admin_ejemplos():
    nuevos = 0
    for nombre, categoria, precio, descripcion in EJEMPLOS:
        if not articulos.find_one({"nombre": nombre}):
            articulos.insert_one({
                "nombre": nombre, "categoria": categoria, "estado": "Disponible",
                "precio": float(precio), "descripcion": descripcion, "imagen": "",
            })
            nuevos += 1
    flash("Se cargaron %d productos de ejemplo." % nuevos, "success")
    return redirect(url_for("admin"))

# ---------------------------------------------------------------------------
# SmartPass 360: pase digital con QR, validación, tablero y PWA
# ---------------------------------------------------------------------------
# Un pedido es la "reserva": al pagar recibe un folio, un token secreto para el
# QR y el estado ACTIVO. Quien decide si un pase vale es esta API, no el QR.
app.jinja_env.globals["qr_svg"] = lambda texto: Markup(svg_qr(texto))
app.jinja_env.globals["segundos_restantes"] = lambda p: (
    max(0, int((p["vence_en"] - datetime.now()).total_seconds())) if p.get("estado") == "ACTIVO" else 0)
app.jinja_env.globals["now_texto"] = lambda: datetime.now().strftime("%d/%m/%Y %H:%M:%S")

def nuevo_folio():
    for _ in range(20):
        folio = "GL-" + secrets.token_hex(3).upper()
        if not pedidos.find_one({"folio_publico": folio}):
            return folio
    return "GL-" + secrets.token_hex(5).upper()

def campos_pase(folio, creado):
    return {
        "folio_publico": folio,
        "token_qr": secrets.token_urlsafe(16),  # aleatorio: no contiene datos personales
        "estado": "ACTIVO",
        "creado_en": creado,
        "vence_en": creado + timedelta(minutes=VIGENCIA_MINUTOS),
        "utilizado_en": None,
        "validado_por": None,
        "historial": [{"estado": "ACTIVO", "fecha": creado, "por": "sistema"}],
    }

def asegurar_pase(p):
    """Pedidos hechos antes de SmartPass no tienen pase: se les crea al consultarlos."""
    if p.get("token_qr") and p.get("folio_publico"):
        return p
    viejo = p.get("estado")
    cambios = campos_pase(p.get("referencia") or nuevo_folio(), p.get("fecha") or datetime.now())
    cambios["pago_estado"] = p.get("pago_estado") or (
        viejo if viejo in ("Pagado", "Pendiente de pago") else "Pagado")
    cambios["referencia"] = cambios["folio_publico"]
    pedidos.update_one({"_id": p["_id"], "token_qr": {"$exists": False}}, {"$set": cambios})
    return pedidos.find_one({"_id": p["_id"]})

def vencer_pases():
    """Marca como VENCIDO todo pase ACTIVO cuya fecha límite ya pasó."""
    ahora = datetime.now()
    pedidos.update_many(
        {"estado": "ACTIVO", "vence_en": {"$lt": ahora}},
        {"$set": {"estado": "VENCIDO"},
         "$push": {"historial": {"estado": "VENCIDO", "fecha": ahora, "por": "sistema"}}},
    )

def cargar_pase(p):
    p = asegurar_pase(p)
    if p["estado"] == "ACTIVO" and p["vence_en"] < datetime.now():
        vencer_pases()
        p = pedidos.find_one({"_id": p["_id"]})
    return p

def url_pase(token):
    base = os.environ.get("PUBLIC_URL", "").rstrip("/") or request.url_root.rstrip("/")
    return base + url_for("pase", token=token)

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

def buscar_pedido_por_codigo(codigo):
    """Acepta el token, el enlace completo del QR o el folio escrito a mano."""
    if not isinstance(codigo, str):
        abort(400, description="El código debe ser texto.")
    codigo = codigo.strip()
    if not codigo or len(codigo) > 300:
        abort(400, description="Escribe o escanea un código válido.")
    en_enlace = re.search(r"/pase/([A-Za-z0-9_-]{16,64})(?:[/?#]|$)", codigo)
    if en_enlace:
        return pedidos.find_one({"token_qr": en_enlace.group(1)})
    if TOKEN_RE.match(codigo):
        return pedidos.find_one({"token_qr": codigo})
    folio = codigo.upper().replace(" ", "")
    if re.fullmatch(r"[A-Z]{2}-[0-9A-F]{6,10}", folio):
        return pedidos.find_one({"folio_publico": folio})
    return None

def pase_publico(p):
    """Solo lo necesario para mostrar el pase: sin dirección, teléfono ni pago."""
    return {
        "folio": p["folio_publico"],
        "estado": p["estado"],
        "cliente": p.get("envio_a", {}).get("nombre", "").split(" ")[0],
        "productos": ["%d × %s" % (i["cantidad"], i["nombre"]) for i in p.get("items", [])],
        "total": p.get("total", 0),
        "creado_en": p["creado_en"].isoformat(),
        "vence_en": p["vence_en"].isoformat(),
        "segundos_restantes": max(0, int((p["vence_en"] - datetime.now()).total_seconds())) if p["estado"] == "ACTIVO" else 0,
        "utilizado_en": p["utilizado_en"].isoformat() if p.get("utilizado_en") else None,
    }

@app.route("/pase/<token>")
def pase(token):
    """Consulta pública del pase por su token (lo que abre el QR con la cámara)."""
    if not TOKEN_RE.match(token):
        abort(404, description="Este pase no existe.")
    p = pedidos.find_one({"token_qr": token})
    if p is None:
        abort(404, description="Este pase no existe.")
    p = cargar_pase(p)
    return render_template("pase.html", pedido=p, url_pase=url_pase(token))

@app.route("/api/pase/<token>")
def api_pase(token):
    if not TOKEN_RE.match(token):
        abort(404, description="PASE NO ENCONTRADO")
    p = pedidos.find_one({"token_qr": token})
    if p is None:
        abort(404, description="PASE NO ENCONTRADO")
    return jsonify(pase_publico(cargar_pase(p)))

def api_admin_requerido(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        usuario = usuario_actual()
        if not usuario:
            abort(401, description="Inicia sesión como administrador.")
        if usuario["rol"] != "admin":
            abort(403, description="Solo el personal autorizado puede validar pases.")
        enviado = request.headers.get("X-CSRF-Token", "")
        if request.method != "GET" and (
                not enviado or not secrets.compare_digest(enviado, session.get("csrf", ""))):
            abort(400, description="La sesión expiró. Recarga la página.")
        return vista(*args, **kwargs)
    return envoltura

def registrar_validacion(p, codigo_texto, resultado, motivo, operador, ahora):
    validaciones.insert_one({
        "fecha": ahora,
        "folio": p["folio_publico"] if p else None,
        "resultado": resultado,
        "motivo": motivo,
        "por": operador,
        "pedido_id": p["_id"] if p else None,
        "recibido": codigo_texto[:40],
    })

MOTIVOS = {
    "UTILIZADO": "PASE YA UTILIZADO",
    "VENCIDO": "PASE VENCIDO",
    "CANCELADO": "PASE CANCELADO",
}

@app.route("/api/validar", methods=["POST"])
@api_admin_requerido
def api_validar():
    cuerpo = request.get_json(silent=True)
    if not isinstance(cuerpo, dict) or "codigo" not in cuerpo:
        abort(400, description="Envía un JSON con el campo codigo.")
    operador = usuario_actual()["nombre"]
    codigo = cuerpo["codigo"]
    vencer_pases()
    p = buscar_pedido_por_codigo(codigo)
    ahora = datetime.now()
    if p is None:
        registrar_validacion(None, str(codigo), "RECHAZADO", "NO_ENCONTRADO", operador, ahora)
        return jsonify({"resultado": "RECHAZADO", "estado": "NO_ENCONTRADO",
                        "motivo": "PASE NO ENCONTRADO"}), 404
    # Un solo paso atómico: solo cambia si sigue ACTIVO y vigente. Si dos personas
    # escanean a la vez, únicamente la primera logra el cambio a UTILIZADO.
    cambio = pedidos.update_one(
        {"_id": p["_id"], "estado": "ACTIVO", "vence_en": {"$gt": ahora}},
        {"$set": {"estado": "UTILIZADO", "utilizado_en": ahora, "validado_por": operador},
         "$push": {"historial": {"estado": "UTILIZADO", "fecha": ahora, "por": operador}}},
    )
    if cambio.modified_count == 1:
        registrar_validacion(p, str(codigo), "ACEPTADO", "OK", operador, ahora)
        datos = pase_publico(pedidos.find_one({"_id": p["_id"]}))
        datos.update({"resultado": "ACEPTADO", "validado_en": ahora.isoformat(),
                      "pago": p.get("pago_estado", "Pagado")})
        return jsonify(datos), 200
    actual = pedidos.find_one({"_id": p["_id"]})
    if actual["estado"] == "ACTIVO":  # seguía ACTIVO pero ya pasó su fecha límite
        vencer_pases()
        actual = pedidos.find_one({"_id": p["_id"]})
    motivo = MOTIVOS.get(actual["estado"], "PASE NO VÁLIDO")
    registrar_validacion(actual, str(codigo), "RECHAZADO", actual["estado"], operador, ahora)
    datos = pase_publico(actual)  # conserva la hora original de utilización
    datos.update({"resultado": "RECHAZADO", "motivo": motivo})
    return jsonify(datos), 409

@app.route("/validar")
@admin_requerido
def validar():
    return render_template("validar.html")

def estadisticas():
    vencer_pases()
    for p in pedidos.find({"token_qr": {"$exists": False}}):
        asegurar_pase(p)
    todos = list(pedidos.find({"token_qr": {"$exists": True}}))
    conteo = {e: 0 for e in ESTADOS_PASE}
    producto_cantidad = {}
    for p in todos:
        conteo[p.get("estado", "ACTIVO")] = conteo.get(p.get("estado", "ACTIVO"), 0) + 1
        if p.get("estado") != "CANCELADO":
            for i in p.get("items", []):
                producto_cantidad[i["nombre"]] = producto_cantidad.get(i["nombre"], 0) + int(i["cantidad"])
    mas = max(producto_cantidad.items(), key=lambda kv: (kv[1], kv[0]), default=None)
    ultimas = []
    for v in validaciones.find().sort("fecha", -1).limit(8):
        ultimas.append({
            "folio": v.get("folio") or "—",
            "resultado": v["resultado"],
            "motivo": v.get("motivo", ""),
            "hora": v["fecha"].strftime("%d/%m %H:%M:%S"),
            "por": v.get("por", ""),
        })
    hoy = datetime.now().date()
    dias = []
    for n in range(6, -1, -1):
        dia = hoy - timedelta(days=n)
        dias.append({
            "dia": dia.strftime("%d/%m"),
            "total": sum(1 for p in todos if p["creado_en"].date() == dia),
        })
    return {
        "total": len(todos),
        "activas": conteo["ACTIVO"],
        "utilizadas": conteo["UTILIZADO"],
        "vencidas": conteo["VENCIDO"],
        "canceladas": conteo["CANCELADO"],
        "mas_solicitado": {"nombre": mas[0], "cantidad": mas[1]} if mas else None,
        "ultimas_validaciones": ultimas,
        "por_dia": dias,
        "actualizado": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    }

@app.route("/tablero")
@admin_requerido
def tablero():
    return render_template("tablero.html")

@app.route("/api/estadisticas")
@api_admin_requerido
def api_estadisticas():
    respuesta = jsonify(estadisticas())
    respuesta.headers["Cache-Control"] = "no-store"
    return respuesta

# --- PWA: manifest, service worker y página sin conexión ---------------------
@app.route("/manifest.webmanifest")
def manifest():
    datos = {
        "name": NOMBRE_TIENDA + " · Tienda de hardware",
        "short_name": NOMBRE_TIENDA,
        "description": "Tienda de componentes de PC con pase digital QR.",
        "lang": "es",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0b1020",
        "theme_color": "#0b1020",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Mis pedidos", "url": "/mis-pedidos", "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192"}]},
        ],
    }
    return Response(jsonify(datos).get_data(), mimetype="application/manifest+json")

@app.route("/sw.js")
def service_worker():
    # Va en la raíz para poder controlar todo el sitio.
    respuesta = make_response(send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript"))
    respuesta.headers["Cache-Control"] = "no-cache"
    respuesta.headers["Service-Worker-Allowed"] = "/"
    return respuesta

@app.route("/offline")
def sin_conexion():
    return render_template("offline.html")

@app.errorhandler(PyMongoError)
def error_mongo(error):
    mensaje = "No fue posible conectar con la base de datos."
    if request.path.startswith("/api/"):
        return jsonify({"error": mensaje}), 503
    return render_template("error.html", mensaje=mensaje), 503

@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
def error_peticion(error):
    if request.path.startswith("/api/"):
        return jsonify({"error": error.description}), error.code
    return render_template(
        "error.html", mensaje=error.description
    ), error.code

@app.route("/ayuda")
def ayuda():
    fecha = datetime.now().strftime("%d/%m/%Y")
    return render_template("ayuda.html", fecha=fecha)

# API REST - Parte 1
def producto_json(producto):
    return {
        "id": str(producto["_id"]),
        "nombre": producto["nombre"],
        "categoria": producto["categoria"],
        "estado": producto["estado"],
        "precio": producto.get("precio", 0),
        "descripcion": producto.get("descripcion", ""),
        "imagen": producto.get("imagen", "")
    }

def leer_json():
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        abort(400, description="Envía un objeto JSON válido.")
    return leer_formulario(datos)

@app.route("/api/productos", methods=["GET", "POST"])
def api_productos():
    if request.method == "POST":
        datos = leer_json()
        resultado = articulos.insert_one(datos)
        producto = buscar_articulo(str(resultado.inserted_id))
        return jsonify(producto_json(producto)), 201
    lista = articulos.find().sort("nombre", 1)
    return jsonify([producto_json(p) for p in lista])

@app.route("/api/productos/<id>", methods=["GET", "PUT", "DELETE"])
def api_producto(id):
    producto = buscar_articulo(id)
    if request.method == "PUT":
        datos = leer_json()
        articulos.update_one({"_id": producto["_id"]}, {"$set": datos})
        return jsonify(producto_json(buscar_articulo(id)))
    if request.method == "DELETE":
        articulos.delete_one({"_id": producto["_id"]})
        return "", 204
    return jsonify(producto_json(producto))

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)