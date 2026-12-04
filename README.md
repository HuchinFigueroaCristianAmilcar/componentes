# Glitch · Tienda de componentes de PC con pase digital (SmartPass 360)

Aplicación web hecha con **Flask + MongoDB Atlas**, publicada en **Render**.
Parte de un CRUD de componentes (nombre, categoría y estado) que se convirtió en una tienda en línea
y, para el tercer parcial, recibió la capa **SmartPass 360**: cada compra genera un **pase digital con QR**
que el personal valida una sola vez, con tablero de resultados y aplicación instalable (PWA).

**Integrantes:** [nombres del equipo] · **Grupo:** [grupo]
**GitHub:** [enlace] · **Render:** https://componentes-pc.onrender.com

## Qué hace
1. **Reserva real:** al pagar, la API valida los datos y guarda el pedido con `folio_publico`, `token_qr`, `estado = ACTIVO`, `creado_en` y `vence_en`.
2. **Pase digital:** pantalla con folio, estado en color, datos del pedido y QR (`/pedido/<id>` para el dueño, `/pase/<token>` para consulta por enlace).
3. **Validación:** `/validar` (solo admin) lee el QR con la cámara o recibe el folio. El servidor decide: acepta una vez y rechaza inexistentes, usados, vencidos y cancelados.
4. **Tablero:** `/tablero` (solo admin) con totales, gráfica, producto más solicitado y últimas validaciones, leídos de MongoDB.
5. **PWA:** manifest, iconos 192/512, service worker y página sin conexión.
6. **Innovación:** compartir pase (menú nativo del celular) y tablero que se actualiza solo cada 10 s. El pase abierto se guarda para mostrarse sin internet.

El QR **solo contiene un enlace con un token aleatorio**; no lleva nombre, teléfono, dirección ni claves.

## Estados del pase
| Estado | Significado | Siguiente |
|---|---|---|
| ACTIVO | Existe, está vigente y no se ha usado | UTILIZADO, VENCIDO o CANCELADO |
| UTILIZADO | El QR ya fue aceptado una vez | No vuelve a ACTIVO |
| VENCIDO | Pasó `vence_en` (a los 5 minutos de la reserva) | Se rechaza |
| CANCELADO | El cliente o el admin lo anuló | Se rechaza |

Un pase nunca tiene dos estados a la vez; `historial` guarda cada cambio con fecha y quién lo hizo.
La validación usa una sola actualización atómica en MongoDB (`estado = ACTIVO` y `vence_en > ahora`),
así que si dos personas escanean al mismo tiempo solo la primera logra el cambio.

## Rutas principales
| Método | Ruta | Para qué |
|---|---|---|
| GET | `/`, `/productos`, `/producto/<id>`, `/informacion` | Tienda |
| POST | `/pago` | Crea el pedido y su pase (ACTIVO) |
| GET | `/pedido/<id>` | Pase del dueño (con detalle) |
| POST | `/pedido/<id>/cancelar` | Cancela un pase ACTIVO |
| GET | `/pase/<token>` | Consulta pública del pase |
| GET | `/api/pase/<token>` | Estado del pase en JSON (sin datos personales) |
| GET | `/validar` | Pantalla del escáner (admin) |
| POST | `/api/validar` | Valida un token, enlace o folio (admin + `X-CSRF-Token`) |
| GET | `/tablero` · `/api/estadisticas` | Tablero y su JSON (admin) |
| GET | `/manifest.webmanifest` · `/sw.js` · `/offline` | PWA |
| GET/POST/PUT/DELETE | `/api/productos[/<id>]` | API del CRUD original |

## Colecciones (base `componentes`)
`articulos` (productos), `usuarios`, `pedidos` (reserva + pase) y `validaciones` (cada intento de escaneo).

## Variables de entorno (Render)
| Variable | Uso |
|---|---|
| `MONGO_URI` | Cadena de conexión de Atlas (**nunca en el repositorio**) |
| `SECRET_KEY` | Firma de sesiones |
| `ADMIN_EMAIL` | (opcional) correo que será administrador |
| `NOMBRE_TIENDA` | (opcional) por defecto `Glitch` |
| `VIGENCIA_MINUTOS` | (opcional) minutos que dura la reserva, por defecto 5 |
| `PUBLIC_URL` | (opcional) URL pública para los enlaces del QR |

## Cómo probar
1. Entrar como cliente, comprar con tarjeta de prueba `4242 4242 4242 4242` (cualquier fecha futura y CVV) → aparece el pase con QR.
2. Entrar como admin → **Validar**: escanear el QR (Chrome en Android) o escribir el folio → **ACEPTADO**.
3. Escanear otra vez → **PASE YA UTILIZADO** con la hora original.
4. **Tablero**: los contadores cambian solos.
5. Instalar desde el menú del navegador ("Instalar app"), apagar internet y abrir el ícono.

La cámara y la instalación requieren HTTPS (Render lo da). La lectura automática del QR usa `BarcodeDetector`
(Chrome/Edge en Android); en otros navegadores se escribe el folio.

## Correr en local
```
pip install -r requirements.txt
set MONGO_URI=...      (en PowerShell: $env:MONGO_URI="...")
python app.py
```
