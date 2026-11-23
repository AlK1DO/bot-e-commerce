try:
    from enum import StrEnum
except ImportError:
    from enum import Enum

    class StrEnum(str, Enum):
        pass


class Intent(StrEnum):
    GREETING = "saludo"
    PRICE = "precio"
    AVAILABILITY = "disponibilidad"
    FEATURES = "caracteristicas"
    WARRANTY = "garantia"
    COMMERCIAL_INFO = "informacion_comercial"
    RECOMMENDATION = "recomendacion"
    COMPARISON = "comparacion"
    PRODUCT_SEARCH = "buscar_producto"
    BUILD_PC = "armar_pc"       # Redirige a la sección "Arma tu PC" de Eagle Gaming
    PC_CATALOG = "catalogo_pcs"  # Navegación y segmentación de catálogos de PCs completas
    HUMAN_SUPPORT = "asesor_humano"  # Deriva al asesor humano / WhatsApp
    UNKNOWN = "desconocida"
