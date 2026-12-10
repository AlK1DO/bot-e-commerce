# Eagle Gaming Perú — Chatbot Inteligente ("A.E.G.I.S. / Eli")

Backend del sistema de atención automatizada, asesoría técnica de hardware y recomendación personalizada de productos tecnológicos para la tienda **Eagle Gaming Perú**, desarrollado con **Python 3.12, FastAPI, Google Gemini API y Google Cloud Firestore**.

---

## 🎯 Alineación con los Objetivos de la Tesis

| Objetivo de la Tesis | Implementación en el Backend |
|---|---|
| **Obj. 1: Tiempos y orientación** | Medición automática de `response_time_ms` en cada turno conversacional y almacenamiento histórico por sesión en Firestore. |
| **Obj. 2: Arquitectura y flujos** | Clasificación híbrida de 13 intenciones (reglas deterministas locales + Google Gemini en fallback), información comercial controlada (envíos, recojo, horarios, ubicaciones, pagos), comparativas, catálogos segmentados de PCs y derivación diferenciada a WhatsApp (soporte/reclamos, ventas corporativas, asesor general). |
| **Obj. 3: Recomendación personalizada** | Búsqueda tolerante a errores tipográficos en el catálogo real, filtrado por categoría y presupuesto (`S/ 2500`, rangos `entre 2000 y 3500`), asesoría técnica de compatibilidad (sockets, RAM, PSU, paneles), memoria conversacional multi-turno y enlace directo a **"Arma tu PC"**. |
| **Obj. 4: Indicadores de evaluación** | Endpoints administrativos en `/api/analytics` con los 3 indicadores clave: **Tiempo de respuesta**, **Tasa de resolución** y **Satisfacción de usuarios (CSAT)** vía `/api/chat/feedback`, además de exportación directa a CSV para Excel/SPSS. |

---

## 🧠 Capacidades Principales del Chatbot

1. **Motor Híbrido de Intenciones (`IntentService` + `LLMService`)**:
   - Resuelve de forma determinista y en milisegundos las consultas frecuentes: `saludo`, `precio`, `disponibilidad`, `caracteristicas`, `garantia`, `informacion_comercial`, `comparacion`, `recomendacion`, `buscar_producto`, `catalogo_pcs`, `armar_pc` y `asesor_humano`.
   - Si la intención no es clara (`desconocida`), consulta a **Google Gemini** (con esquema JSON estricto y timeout configurable) y, si continúa siendo una duda abierta, usa síntesis conversacional basada en el catálogo.
   - Si Gemini no está disponible o `AI_PROVIDER=none`, el bot opera íntegramente con reglas locales.
2. **Búsqueda Normalizada (`search_normalizer.py`)**:
   - Corrige errores tipográficos comunes (`monitr`, `procesdor`, `tinen`, `armads`), normaliza variantes de RAM (`16 de ram` → `16gb`), GPUs (`rtx4060` → `rtx 4060`), almacenamiento (`1 tb` → `1tb`), tasas de refresco (`144 hz` → `144hz`) y plurales.
3. **Asesoría Técnica de Hardware (`HardwareAdvisorService`)**:
   - Responde dudas sobre compatibilidad de placas madre y sockets (**Intel LGA1700**, **AMD AM4**, **AMD AM5**), diferencias entre paneles **IPS vs VA**, **DDR4 vs DDR5**, cálculo aproximado de **fuentes de poder (Watts)**, cuello de botella y recomendaciones para **ingeniería/programación**.
4. **Catálogos Segmentados de PCs Completas**:
   - Menú interactivo y filtrado por línea (**PC Completa Gamer**, **PC Completa Oficina**, **PC Completa Ingeniería**), además de redirección a `BUILD_PC_URL` (`/arma-tu-pc`).
5. **Contexto Conversacional Multi-Turno (`ConversationContextService`)**:
   - Mantiene historial reciente (hasta 10 turnos por sesión con TTL de 30 minutos), últimos productos mostrados y flujo activo de recomendación por presupuesto/tipo.

---

## 📁 Estructura del Proyecto

```text
bot-e-commerce/
├── .env.example
├── .gitignore
├── LICENSE
├── mypy.ini
├── README.md
├── requirements.txt
└── app/
    ├── main.py                         # App FastAPI, CORS, Rate Limiter, Security Headers
    ├── api/
    │   ├── chat_routes.py              # /api/chat, /api/chat/history, /api/chat/feedback
    │   ├── product_routes.py           # /api/products, /api/products/{id}
    │   └── analytics_routes.py         # /api/analytics/summary, /export, /cleanup
    ├── ai/
    │   ├── intent_service.py           # Reglas locales, anti-injection, extracción de query
    │   ├── llm_service.py              # Orquestación y validación JSON/texto con IA
    │   └── providers/
    │       ├── base_provider.py
    │       └── gemini_provider.py      # Cliente HTTP asíncrono para Gemini REST API
    ├── core/
    │   └── config.py                   # Carga de variables de entorno (.env)
    ├── database/
    │   ├── collections.py              # Nombres de colecciones Firestore
    │   └── firebase.py                 # Inicialización singleton de Firebase Admin
    ├── domain/
    │   ├── commercial_information.py   # Políticas verificadas (envíos, recojo, horarios, pagos)
    │   ├── intents.py                  # Enum de intenciones
    │   ├── product_filters.py          # Filtros y parseo seguro de precios/stock
    │   ├── recommendation_rules.py     # Reglas de recomendación de procesadores
    │   └── search_normalizer.py        # Normalización y matching estricto de catálogo
    ├── repositories/
    │   ├── conversation_repository.py  # Persistencia, feedback y métricas en Firestore
    │   └── product_repository.py       # Lectura del catálogo desde Firestore + caché
    ├── schemas/
    │   └── chat.py                     # Esquemas Pydantic y sanitización Anti-XSS
    └── services/
        ├── catalog_cache.py            # Caché en memoria con TTL
        ├── chat_service.py             # Orquestador principal del flujo conversacional
        ├── commercial_service.py
        ├── conversation_context_service.py
        ├── hardware_advisor_service.py
        ├── product_service.py
        ├── prompt_service.py
        └── recommendation_service.py
```

---

## 🚀 Inicio Rápido (Local)

### 1. Requisitos
- **Python 3.12+**
- Credenciales de Firebase Admin en `credentials/firebase-service-account.json`
- Archivo `.env` configurado en la raíz del proyecto (puedes copiar `.env.example`)

### 2. Entorno virtual e instalación de dependencias
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Variables de entorno (`.env`)
| Variable | Descripción | Valor por defecto / ejemplo |
|---|---|---|
| `APP_ENV` | Entorno (`development` o `production`) | `development` |
| `APP_NAME` | Nombre de la API | `Eagle Gaming Chatbot` |
| `FRONTEND_URL` | Origen(es) CORS permitidos separados por coma | `https://proyecto-eaglegaming.vercel.app,http://localhost:5173` |
| `AI_PROVIDER` | Proveedor de IA (`gemini` o `none`) | `gemini` |
| `GEMINI_API_KEY` | API key de Google Gemini | *(requerida si `AI_PROVIDER=gemini`)* |
| `GEMINI_MODEL` | Modelo de Gemini a utilizar | `gemini-4-hydrogen` |
| `GEMINI_TIMEOUT_SECONDS` | Timeout de llamadas a Gemini (segundos) | `8` |
| `CATALOG_TTL_SECONDS` | TTL de la caché del catálogo en memoria | `900` |
| `FIREBASE_CREDENTIALS_PATH` | Ruta al JSON de cuenta de servicio | `credentials/firebase-service-account.json` |
| `ANALYTICS_API_KEY` | Clave para `/api/analytics/*` | `dev-only` |
| `BUILD_PC_URL` | Ruta o URL de la sección "Arma tu PC" | `/arma-tu-pc` |
| `WHATSAPP_NUMBER` | Número de WhatsApp sin `+` ni espacios | `51986638034` |

### 4. Ejecutar el servidor local
```powershell
uvicorn app.main:app --reload
```
- **API Base:** `http://localhost:8000`
- **Healthcheck:** `GET http://localhost:8000/health`
- **Swagger UI:** `http://localhost:8000/docs` *(solo activo cuando `APP_ENV != production`)*
- **ReDoc:** `http://localhost:8000/redoc` *(solo activo cuando `APP_ENV != production`)*

### 5. Despliegue en Render (Piloto con Frontend en Vercel)
- **Root Directory:** *(dejar vacío / raíz del repositorio)*
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Variables de entorno recomendadas en Render:**
  - `APP_ENV=development` (en fase piloto si deseas `/docs` activo) o `production`
  - `FRONTEND_URL=https://proyecto-eaglegaming.vercel.app`
  - `AI_PROVIDER=gemini`, `GEMINI_API_KEY=<tu-key>`, `GEMINI_MODEL=gemini-4-hydrogen`
  - `ANALYTICS_API_KEY=<clave-segura>`
  - `FIREBASE_CREDENTIALS_PATH=/etc/secrets/firebase-service-account.json` (subiendo el JSON como *Secret File* en Render)

---

## 📡 Contrato de Endpoints de la API

### 1. Salud del servicio
- **`GET /`**: Mensaje de estado general de la API.
- **`GET /health`**: Retorna `{"status": "ok", "environment": "<APP_ENV>"}`.

### 2. Chatbot (`/api/chat`)

#### `POST /api/chat`
Procesa un mensaje del usuario. Rate limit: **20 req/min por IP**.
- **Request Body:**
  ```json
  {
    "message": "Recomiéndame una laptop gamer por 3500 soles",
    "session_id": "sesion-uuid-1234",
    "user_id": "usr-5678"
  }
  ```
- **Response (200 OK):**
  ```json
  {
    "message": "¡Aquí tienes las mejores opciones de laptop dentro de tu presupuesto! 🚀 ...",
    "intent": "recomendacion",
    "resolved": false,
    "products": [
      {
        "id": "prod-1",
        "name": "Laptop Lenovo Legion 5",
        "summary": "Ryzen 7 · 16GB RAM",
        "price": 3499.0,
        "stock": 5,
        "image_url": "https://...",
        "product_url": "/producto/prod-1"
      }
    ],
    "quick_replies": ["¿Cómo se paga?", "¿Hacen envíos a provincia?", "¿Tienen garantía?"],
    "response_time_ms": 284.5
  }
  ```

#### `GET /api/chat/history/{session_id}?limit=50`
Recupera hasta `limit` mensajes previos (rango `1..200`) de la sesión en Firestore. Rate limit: **10 req/min por IP**.

#### `POST /api/chat/feedback`
Registra la calificación de satisfacción del cliente (1 a 5 estrellas, comentario opcional de hasta 300 caracteres). Rate limit: **10 req/min por IP**.
- **Request Body:**
  ```json
  {
    "session_id": "sesion-uuid-1234",
    "rating": 5,
    "comment": "Muy rápida y acertada la recomendación",
    "user_id": "usr-5678"
  }
  ```

### 3. Catálogo de Productos (`/api/products`)

- **`GET /api/products`**: Búsqueda con filtros opcionales (`categoria`, `marca`, `precio_min`, `precio_max`, `solo_stock`, `texto`). Rate limit: **60 req/min por IP**.
- **`GET /api/products/{product_id}`**: Detalle completo de un producto por ID de Firestore. Rate limit: **60 req/min por IP**.

### 4. Administración y Métricas (`/api/analytics`)
*(Protegidos mediante header `X-Api-Key` o parámetro `?api_key=` comparado en tiempo constante; por defecto `dev-only` si `ANALYTICS_API_KEY` no está definida).*

#### `GET /api/analytics/summary`
Rate limit: **30 req/min por IP**. Retorna el consolidado de métricas evaluativas:
```json
{
  "total_messages": 128,
  "resolved_count": 115,
  "resolution_rate_pct": 89.8,
  "avg_response_time_ms": 312.4,
  "min_response_time_ms": 45.2,
  "max_response_time_ms": 820.1,
  "top_intents": [
    {"intent": "precio", "count": 42},
    {"intent": "recomendacion", "count": 31},
    {"intent": "disponibilidad", "count": 25}
  ],
  "satisfaction": {
    "total_ratings": 38,
    "avg_rating_stars": 4.76,
    "satisfaction_rate_pct": 94.7,
    "stars_breakdown": {"1": 0, "2": 1, "3": 1, "4": 8, "5": 28}
  }
}
```

#### `GET /api/analytics/export?format=csv`
Rate limit: **10 req/min por IP**. Descarga directa del archivo **`metricas_chatbot_eagle_gaming.csv`** con interacciones, tiempos, intenciones y calificaciones para análisis en Excel o SPSS.

#### `DELETE /api/analytics/cleanup?days=30`
Rate limit: **5 req/min por IP**. Elimina sesiones con más de `days` días de inactividad (`1..365`) junto con sus mensajes en Firestore.

---

## 🛡️ Seguridad y Rendimiento Implementados

1. **Cabeceras de Seguridad HTTP**: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `X-XSS-Protection: 1; mode=block`, `Referrer-Policy: strict-origin-when-cross-origin` y `Server: EagleGaming-API`.
2. **Sanitización Anti-XSS y Validación de Entrada**: Limpieza de etiquetas HTML en mensajes y comentarios, límite de 500 caracteres por mensaje y validación estricta de `session_id` (`^[a-zA-Z0-9_\-]{1,128}$`).
3. **Rate Limiting**: Control por IP con `slowapi` en todos los endpoints de chat, catálogo y analítica.
4. **Anti-Prompt-Injection**: Detección previa por patrones maliciosos antes de consultar a Gemini y reglas explícitas de entrada no confiable en los prompts.
5. **Aislamiento de Errores**: Manejador global de excepciones `500` para evitar exponer stack traces o rutas locales.
6. **Endurecimiento en Producción**: Cuando `APP_ENV=production`, se desactivan `/docs`, `/redoc`, `/openapi.json` y `/preview`.
