"""Clasificación inicial por reglas; no consulta catálogo ni proveedores de IA."""

import re

from app.domain.intents import Intent
from app.domain.search_normalizer import normalize_search

# Palabras y frases que indican que el mensaje es claramente fuera del negocio
_OUT_OF_SCOPE_TERMS = {
    "restaurante", "receta", "clima", "politica", "eleccion", "elecciones",
    "casa", "vivienda", "hotel", "viaje", "medicina", "enfermedad",
    "tarea", "revolucion", "futbol", "partido",
}

# Señales de prompt injection — si el usuario intenta cambiar el comportamiento del bot
_INJECTION_PATTERNS = re.compile(
    r"\b(ignora|ignore|olvida|forget|override|system prompt|instrucciones anteriores"
    r"|actua como|act as|pretend|jailbreak|dan mode|modo libre|no eres|bypass)\b",
    re.IGNORECASE,
)


_RECLAMO_RE = re.compile(
    r"\b(reclamo\w*|queja\w*|devolucion\w*|devolver|reembolso\w*|fallad\w*|falla\s+de\s+fabrica"
    r"|producto\s+defectuoso|cambio\s+de\s+producto|libro\s+de\s+reclamaciones|estafa\w*|inconveniente\w*)\b"
)

_NEGOCIACION_RE = re.compile(
    r"\b(por\s+mayor|al\s+por\s+mayor|corporativ\w*|lote\s+de\s+pcs?"
    r"|descuento\s+(?:por\s+volumen|especial|adicional|al\s+por\s+mayor)"
    r"|negociar\s+precio|cotizacion\s+corporativa|licitacion\w*)\b"
)

_PC_CATALOG_EXPLICIT_RE = re.compile(
    r"\b(catalogos?\s+(?:de\s+)?(?:pc|computadora)|ver\s+catalogos?|catalogo\s+completo"
    r"|gama\s+de\s+pc|lineas?\s+de\s+pc"
    r"|ver\s+pc\s+(?:completa\s+)?(?:de\s+)?(?:gamer\w*|gaming|oficina\w*|office|ingenieria\w*|diseno))\b"
)

_PC_SEGMENT_RE = re.compile(
    r"\bpc\s+(?:completa\s+)?(?:de\s+|para\s+)?(?:gamer\w*|gaming|oficina\w*|office|ingenieria\w*|diseno)\b"
)

_PC_SPECIFIC_QUERY_RE = re.compile(
    r"\b(precio\w*|cuesta\w*|vale\w*|costo\w*|stock|disponib\w*|agotad\w*|tienen|hay"
    r"|garantia\w*|recomienda\w*|presupuesto|soles?|hasta|rtx|gtx|rx|ryzen|i[3579]"
    r"|\d+(?:gb|tb|hz)|\d{3,6})\b"
)


class IntentService:
    OUT_OF_SCOPE_TERMS = _OUT_OF_SCOPE_TERMS

    def is_out_of_scope(self, message: str) -> bool:
        return bool(self.OUT_OF_SCOPE_TERMS & set(normalize_search(message).split()))

    def is_injection_attempt(self, message: str) -> bool:
        """Detecta intentos de prompt injection para ignorarlos antes de enviarlos a Gemini."""
        return bool(_INJECTION_PATTERNS.search(message))

    @staticmethod
    def classify_human_support_reason(message: str) -> str:
        """Clasifica el motivo de derivación a asesor humano: 'reclamo', 'negociacion' o 'general'."""
        norm = normalize_search(message)
        if _RECLAMO_RE.search(norm):
            return "reclamo"
        if _NEGOCIACION_RE.search(norm):
            return "negociacion"
        return "general"

    def extract_product_query(self, message: str) -> str:
        """Retira frases de consulta y relleno conversacional; conserva marca, modelo y términos técnicos."""
        text = normalize_search(message)
        text = re.sub(
            r"\b(?:cuanto cuesta|cuanto vale|que precio tiene|que garantia tiene"
            r"|que caracteristicas tiene|que especificaciones tiene)\b",
            " ",
            text,
        )
        # Limpiar modismos y frases de relleno conversacional ("en sí", "ya tengo la compu pero busco...")
        text = re.sub(
            r"\b(?:en\s+si|en\s+realidad|la\s+verdad|bueno|mira|oye|por\s+cierto)\b",
            " ",
            text,
        )
        text = re.sub(
            r"\b(?:ya\s+)?tengo\s+(?:la\s+|una\s+|mi\s+)?(?:compu|computadora|pc|laptop|equipo|maquina|placa)\b",
            " ",
            text,
        )
        text = re.sub(
            r"\b(?:pero|sino\s+que|solo|solamente)\s+(?:busco|quiero|necesito|deseo)\b",
            " ",
            text,
        )
        # Limpiar rangos y montos de presupuesto con moneda o palabras clave (sin borrar modelos como 3050/4090)
        text = re.sub(
            r"\b(?:entre|desde)\s*(?:s\s*/?\s*)?\d{3,6}\s*(?:y|a|hasta)\s*(?:s\s*/?\s*)?\d{3,6}(?:\s*(?:soles?|lucas))?\b",
            " ",
            text,
        )
        text = re.sub(
            r"\b(?:hasta|maximo|minimo|presupuesto(?:\s+de)?)\s*(?:s\s*/?\s*)?\d{3,6}(?:\s*(?:soles?|lucas))?\b",
            " ",
            text,
        )
        text = re.sub(
            r"\b(?:por|con|de)\s*(?:s\s*/?\s*)?\d{3,6}\s*(?:soles?|lucas)\b|\bs\s*/\s*\d{3,6}\b|\b\d{3,6}\s*(?:soles?|lucas)\b",
            " ",
            text,
        )
        # Limpiar negaciones y correcciones del cliente ("te pedi monitor no pc completa", "no quiero laptop")
        text = re.sub(
            r"\bno\s+(?:(?:te\s+)?(?:pedi|quiero|busco|necesito|dije|era|es)\s+)?"
            r"(?:pc\s+completa|pc|computadora\w*|laptop\w*|combos?|eso|esa|esos|esas)\b",
            " ",
            text,
        )
        text = re.sub(r"\b(?:te|le)\s+(?:pedi|dije|pregunte|solicite)\b", " ", text)
        stopwords = {
            "hola", "por", "favor", "quiero", "quisiera", "saber", "el", "la",
            "los", "las", "lo", "al", "a", "un", "una", "de", "del", "para", "me", "te",
            "puedes", "dime", "dices", "decir", "podrias", "podria", "dame",
            "pedi", "pedir", "dije", "pregunte", "no", "ni", "nada",
            "necesito", "necesitamos", "necesitar", "venden", "vende", "vendan",
            "mostrar", "muestra", "busco", "buscar", "buscando", "comprar",
            "precio", "precios", "cuesta", "cuanto", "vale", "costo", "tiene",
            "tienen", "tienes", "hay", "stock", "disponible", "disponibilidad", "en",
            "garantia", "caracteristicas", "especificaciones", "que", "es",
            "esta", "este", "esto", "estos", "estas", "ese", "esa", "eso", "esos", "esas",
            "aquel", "aquella", "mismo", "misma", "anterior", "cual", "cuales",
            "producto", "ver", "con", "sin", "sobre", "su", "sus", "mi", "tu",
            "juego", "juegos", "jugar", "gaming", "gamer",
            "compara", "comparar", "comparacion", "comparativa", "diferencia", "diferencias",
            "vs", "versus", "mejor", "peor", "conviene", "convenir", "frente", "entre",
            "recomienda", "recomiendas", "recomiendame", "recomendacion", "aconseja", "aconsejas",
            "presupuesto", "opcion", "opciones", "soles", "lucas",
            "bueno", "buena", "buenos", "buenas", "ideal",
            "si", "ya", "pero", "solo", "solamente", "unicamente", "mejor",
            "actualmente", "tambien", "pues", "bien",
            "y", "o", "e", "u",
        }
        return " ".join(word for word in text.split() if word not in stopwords)

    # Una intención principal por mensaje. El orden resuelve consultas mixtas.
    RULES = (
        (Intent.HUMAN_SUPPORT,   r"\b(asesor(?:a|es|as)?|humanos?|personas?|agentes?|soporte|whatsapp|wsp|contacto|telefono|celular|llamar)\b|\b(?:hablar|comunicar\w*)\s+con\s+(?:un|una|alguien|humano|asesor)\b|\batencion\s+al\s+cliente\b|\b(informacion\s+personalizada|atencion\s+personalizada)\b"),
        (Intent.COMMERCIAL_INFO, r"\b(envio\w*|despacho\w*|delivery|recojo\w*|retiro|horario\w*|ubicacion\w*|direccion\w*|sector|paqueteria\w*|courier|dni|mercado libre|olva|flex)\b"),
        (Intent.BUILD_PC,        r"\b(arma\w*\s+(?:tu|mi|una|su)\s+pc|armar\s+pc|como\s+armar|armo\s+mi\s+pc|pc\s+personaliz\w*|configura\w*\s+pc|construi\w*\s+pc|quiero\s+armar|ensambla\w*)\b"),
        (Intent.COMPARISON,      r"\b(compara\w*|diferencia\w*|vs|versus|frente\s+a)\b|\b(?:cual|que)\s+(?:es\s+mejor|me\s+conviene\w*|conviene)\b|\b(?:rtx|gtx|rx)\s*\d{3,4}\s+(?:o|y)\s+(?:una?\s+)?(?:rtx|gtx|rx)\s*\d{3,4}\b"),
        (Intent.WARRANTY,        r"\b(garantia|garantias)\b"),
        (Intent.RECOMMENDATION,  r"\b(recomienda\w*|recomendacion\w*|aconseja\w*|presupuesto)\b|\bcual me conviene\b"),
        (Intent.PRICE,           r"\b(precio\w*|cuesta\w*|cuanto vale\w*|costo\w*)\b"),
        (Intent.AVAILABILITY,    r"\b(stock|disponib\w*|agotad\w*|tienen|tienes|hay|queda\w*)\b"),
        (Intent.FEATURES,        r"\b(caracteristica\w*|especificacion\w*)\b|\b(que|cuanta|cuanto)\b.*\b(ram|memoria|procesador|pantalla|almacenamiento|graficos)\b|\b(que tiene|que trae)\b"),
        (Intent.PRODUCT_SEARCH,  r"\b(busco|buscar|buscando|muestra\w*|ver|comprar|laptop\w*|monitor\w*|teclado\w*|mouse|raton\w*|procesador\w*|memoria\w*|ram|ssd|hdd|nvme|rtx|gtx|rx|gpu\w*|tarjeta\w*|grafica\w*|fuente\w*|placa\w*|cooler\w*|gabinete\w*|audifono\w*|pc|periferico\w*|componente\w*|accesorio\w*|i[3579]|\d+(?:gb|tb|hz)|\d{4})\b"),
    )

    def detect_intent(self, message: str) -> Intent:
        text = normalize_search(message)
        if _RECLAMO_RE.search(text) or _NEGOCIACION_RE.search(text):
            return Intent.HUMAN_SUPPORT
        for intent, pattern in self.RULES:
            if intent == Intent.COMPARISON and (
                _PC_CATALOG_EXPLICIT_RE.search(text)
                or (_PC_SEGMENT_RE.search(text) and not _PC_SPECIFIC_QUERY_RE.search(text))
            ):
                return Intent.PC_CATALOG
            if re.search(pattern, text):
                return intent
        if re.fullmatch(
            r"(?:hola|buenas|buenos dias|buenas tardes|buenas noches)"
            r"(?:\s+(?:a\s*e\s*g\s*i\s*s|aegis|eagle|asistente|amiga|amigo|que tal|como estas))?",
            text,
        ):
            return Intent.GREETING
        return Intent.UNKNOWN
