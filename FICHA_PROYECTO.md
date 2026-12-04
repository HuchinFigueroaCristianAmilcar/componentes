# Ficha del proyecto · Glitch / SmartPass 360

**Nombre:** Glitch · **Servicio:** venta de componentes de PC con entrega validada por pase QR
**Integrantes:** [nombres] · **Grupo:** [grupo]

## Radiografía de la API (Paso 1)
| Pregunta | Respuesta |
|---|---|
| Acción principal | Comprar componentes de PC |
| Ruta que crea la operación | `POST /pago` |
| Dónde se guarda | Base `componentes`, colección `pedidos` |
| Cómo se identifica | `folio_publico` (GL-XXXXXX) y `token_qr` |
| Qué devuelve al frontend | Redirige a `/pedido/<id>` con el pase |
| Ruta que consulta | `GET /pase/<token>` y `GET /api/pase/<token>` |
| Panel administrativo | Sí: `/admin`, `/validar`, `/tablero` |

## Matriz de adaptación
| Ya tenía | Agregué | Resultado |
|---|---|---|
| Carrito y pago simulado | Folio, token, estado ACTIVO y vigencia | Pantalla con pase |
| Colección `pedidos` | `estado`, `token_qr`, fechas, `historial` | Pase verificable |
| Consulta de pedido | `/pase/<token>` público | Pase recuperable |
| Panel de productos | `/validar`, `/tablero`, `validaciones` | Control y estadísticas |
| Sitio en Render | Manifest, iconos, service worker, `/offline` | App instalable |

## Campos del pase
`folio_publico`, `token_qr`, `estado`, `creado_en`, `vence_en`, `utilizado_en`, `validado_por`, `historial`, `items` (detalle).
(El estado de pago pasó a `pago_estado`.)

## Decisiones del equipo
- Folio: `GL-` + 6 caracteres hexadecimales aleatorios.
- Vigencia: la reserva dura 5 minutos desde la compra; después el pase pasa a VENCIDO y la pantalla muestra una cuenta regresiva.
- El cliente ve: folio, estado, nombre, productos, total y vigencia. El administrador además ve dirección, teléfono y pago.
- Si se cancela o vence: el validador lo rechaza y no lo modifica.

## Innovación elegida
- **¿Qué problema resuelve?** El cliente comparte su pase con quien recibirá el pedido, y el administrador ve las validaciones al instante.
- **¿Quién la usa?** Cliente (compartir) y administrador (tablero en vivo).
- **¿Qué dato necesita?** El enlace del pase y la API `/api/estadisticas`.
- **¿Cómo se prueba?** Caso normal: compartir el pase y ver el tablero actualizarse tras una validación. Caso de error: sin soporte de compartir se copia el enlace; sin conexión el tablero avisa y reintenta.
- **Evidencia:** captura o video durante el Demo Day.

## Pruebas (llenar con la fecha y el resultado en Render)
| ID | Prueba | Esperado | Resultado |
|---|---|---|---|
| T01 | Reserva correcta | Guarda ACTIVO y entrega pase | |
| T02 | Datos incompletos | Rechaza con mensaje claro | |
| T03 | Producto agotado | No crea reserva | |
| T04 | Primer escaneo | Acepta y cambia a UTILIZADO | |
| T05 | Segundo escaneo | Rechaza y conserva la primera hora | |
| T06 | Token inexistente | PASE NO ENCONTRADO | |
| T07 | Pase vencido | Rechaza como VENCIDO | |
| T08 | Pase cancelado | Rechaza sin modificarlo | |
| T09 | Cámara denegada | Permite escribir folio / explica cómo habilitar | |
| T10 | Sin internet | Muestra pantalla sin conexión | |
| T11 | Vista móvil | Sin texto cortado ni scroll horizontal | |
| T12 | Versión publicada | Funciona con MongoDB y conserva datos | |

## Para probar T07 (vencido) en Render
En Atlas, edita un pedido ACTIVO y pon `vence_en` en una fecha pasada, o simplemente espera 5 minutos después de comprar sin validar el pase.
