import inspect
import logging
import re
from urllib.parse import quote

from app.ai.intent_service import IntentService
from app.ai.llm_service import LLMService
from app.core.config import settings
from app.domain.intents import Intent
from app.domain.product_filters import ProductFilters, parse_number
from app.domain.recommendation_rules import is_processor_request
from app.domain.search_normalizer import normalize_search
from app.repositories.conversation_repository import ConversationRepository
from app.schemas.chat import ChatResponse, ProductSummary
from app.services.commercial_service import CommercialService
from app.services.conversation_context_service import ConversationContextService
from app.services.hardware_advisor_service import HardwareAdvisorService
from app.services.recommendation_service import RecommendationService


class ChatService:

    OUT_OF_SCOPE_MESSAGE = (
        "¡Qué tal gamer! 🦅 Soy A.E.G.I.S., especialista en hardware de Eagle Gaming. Estoy aquí para ayudarte con "
        "precios, stock, compatibilidad de componentes, garantías y envíos. ¿Qué producto o setup estás buscando?"
    )

    # ─── Helpers de número ──────────────────────────────────────────────────────

    @staticmethod
    def _number(value, *, integer=False):
        return parse_number(value, integer=integer)

    @staticmethod
    def _product_summary(product: dict) -> str | None:
        fields = (
            "procesador", "memoria_ram", "tarjeta_de_video", "graficos",
            "pantalla", "almacenamiento",
        )
        details = [str(product[field]).strip() for field in fields if product.get(field)]
        return " · ".join(details[:2]) or None

    def _to_product_summary(self, product: dict) -> ProductSummary:
        prod_id = str(product.get("id") or "")
        # En el frontend de Eagle Gaming, la ficha de cada producto se encuentra en /producto/:id
        product_url = f"/producto/{prod_id}" if prod_id else None

        # Resolver URL de imagen si está presente
        image = product.get("url") or product.get("imagen") or product.get("url1")
        image_url = str(image).strip() if (isinstance(image, str) and (image.startswith("http") or image.startswith("/"))) else None

        return ProductSummary(
            id=prod_id,
            name=product.get("titulo") or "Producto sin título",
            summary=self._product_summary(product),
            price=self._number(product.get("precio")),
            stock=self._number(product.get("stock"), integer=True),
            image_url=image_url,
            product_url=product_url,
        )

    # ─── Constructor ────────────────────────────────────────────────────────────

    def __init__(
        self,
        product_service=None,
        llm_service=None,
        context_service=None,
        conversation_repo=None,
    ):
        self.intent_service = IntentService()
        self.product_service = product_service
        self.llm_service = llm_service if llm_service is not None else LLMService()
        self.commercial_service = CommercialService()
        self.hardware_advisor = HardwareAdvisorService()
        self.context_service = context_service or ConversationContextService()
        self.conversation_repo = conversation_repo or ConversationRepository()

    # ─── Lazy product service ───────────────────────────────────────────────────

    def _ensure_product_service(self):
        if self.product_service is None:
            from app.services.product_service import ProductService
            self.product_service = ProductService()

    def _safe_search_products(self, filters: ProductFilters) -> tuple[list[dict], bool]:
        """Consulta el catálogo tolerando fallos temporales de Firestore (ej. 429 Quota exceeded)."""
        self._ensure_product_service()
        try:
            return self.product_service.search_products(filters), True
        except Exception as exc:
            logging.getLogger(__name__).warning("Catálogo no disponible temporalmente: %s", exc)
            return [], False

    def _catalog_unavailable_message(self) -> str:
        phone = settings.WHATSAPP_NUMBER
        display = self._format_whatsapp_display(phone)
        wa_text = quote("Hola Eagle Gaming Perú, necesito consultar precio y stock de un producto.")
        wa_link = f"https://wa.me/{phone}?text={wa_text}"
        return (
            "En este momento el catálogo en tiempo real está temporalmente saturado y no puedo consultar precios o stock exactos 😅.\n\n"
            f"Puedes volver a intentarlo en unos minutos o escribirnos directo por WhatsApp: 📱 [Contactar al {display}]({wa_link})"
        )

    # ─── Helpers de síntesis LLM y WhatsApp ────────────────────────────────────

    async def _synthesize_llm_response(
        self,
        user_message: str,
        intent: str,
        products: list[dict],
        history: list[dict] | None = None,
        *,
        include_pantalla: bool = False,
        include_summary: bool = False,
    ) -> str | None:
        if not products or not hasattr(self.llm_service, "generate_response"):
            return None
        products_context = []
        for p in products:
            item = {
                "nombre": p.get("titulo") or "Producto sin título",
                "precio": p.get("precio"),
                "stock": p.get("stock"),
                "garantia": p.get("garantia"),
                "procesador": p.get("procesador"),
                "memoria_ram": p.get("memoria_ram"),
                "graficos": p.get("graficos") or p.get("tarjeta_de_video"),
                "almacenamiento": p.get("almacenamiento"),
            }
            if include_pantalla:
                item["pantalla"] = p.get("pantalla")
            if include_summary:
                item["caracteristicas"] = self._product_summary(p)
            products_context.append(item)
        try:
            gen_call = self.llm_service.generate_response(
                user_message=user_message,
                intent=intent,
                products_context=products_context,
                history=history,
            )
            res = await gen_call if inspect.isawaitable(gen_call) else gen_call
            return res.strip() if isinstance(res, str) and res.strip() else None
        except Exception:
            return None

    @staticmethod
    def _format_whatsapp_display(phone: str) -> str:
        digits = re.sub(r"\D", "", phone)
        local = digits[2:] if digits.startswith("51") and len(digits) == 11 else digits
        if len(local) == 9:
            return f"{local[:3]} {local[3:6]} {local[6:]}"
        return phone

    # ─── Quick Replies automáticos ──────────────────────────────────────────────

    @staticmethod
    def _generate_quick_replies(intent: Intent, has_products: bool) -> list[str]:
        if intent == Intent.GREETING:
            return ["🎮 Catálogos de PCs", "🔥 Laptops gamer", "🛠️ Arma tu PC", "📦 Envíos a provincia"]
        if intent == Intent.PC_CATALOG:
            return ["🎮 PC Completa Gamer", "💼 PC Completa Oficina", "⚙️ PC Completa Ingeniería"]
        if intent == Intent.COMMERCIAL_INFO:
            return ["¿Tienen tienda física?", "¿Cómo hago el pago?", "🎮 Catálogos de PCs", "Ver laptops"]
        if intent == Intent.RECOMMENDATION:
            return ["Presupuesto de S/ 2500", "Presupuesto de S/ 3500", "🎮 PC Gamer", "Laptops para estudio"]
        if intent == Intent.COMPARISON:
            return ["Ver precios", "¿Tienen stock?", "¿Tienen garantía?"]
        if intent == Intent.BUILD_PC:
            return ["Ver procesadores", "Ver tarjetas de video", "Ver memorias RAM", "Hablar con asesor"]
        if intent == Intent.HUMAN_SUPPORT:
            return ["📱 Abrir WhatsApp", "🎮 Catálogos de PCs", "🛠️ Arma tu PC", "Ver laptops"]
        if has_products:
            return ["¿Cuál es el costo de envío?", "¿Tienen garantía?", "¿Cómo se paga?"]
        return ["🎮 Catálogos de PCs", "Laptops", "Procesadores", "Monitores"]

    # ─── Respuestas del catálogo ────────────────────────────────────────────────

    async def _catalog_response(
        self,
        message: str,
        intent: Intent,
        query: str | None = None,
        history: list[dict] | None = None,
        session_id: str | None = None,
    ) -> ChatResponse:
        if query is None:
            query = self.intent_service.extract_product_query(message)
        if not query and session_id:
            query = self.context_service.get_last_product_query(session_id)
        if not query:
            return ChatResponse(
                message="¿Qué producto o modelo estás buscando? Puedo ayudarte con precios, stock y características 😊",
                intent=intent.value, resolved=False,
                quick_replies=self._generate_quick_replies(intent, False),
            )
        p_min, p_max = (None, None)
        if intent == Intent.RECOMMENDATION:
            p_min, p_max = self._extract_budget_range(message)
            if p_min is None and p_max is None:
                single_budget = self._recommendation_budget(message)
                if single_budget is not None:
                    p_max = float(single_budget)
        products, catalog_ok = self._safe_search_products(
            ProductFilters(texto=query, precio_min=p_min, precio_max=p_max)
        )
        if not catalog_ok:
            return ChatResponse(
                message=self._catalog_unavailable_message(),
                intent=intent.value,
                resolved=False,
                quick_replies=["📱 Abrir WhatsApp", "🛠️ Arma tu PC", "📦 Envíos a provincia"],
            )
        if not products:
            return ChatResponse(
                message=f"No encontré resultados para '{query}'. Prueba con la marca, modelo o categoría. ¡Puedo ayudarte a buscar de otra forma!",
                intent=intent.value, resolved=False,
                quick_replies=self._generate_quick_replies(intent, False),
            )
        if session_id:
            self.context_service.set_last_product_query(session_id, query)
        shown_products = products[:5]
        if session_id and shown_products:
            self.context_service.set_last_products(session_id, shown_products)
        summaries = [self._to_product_summary(p) for p in shown_products]
        multiple = len(products) > 1

        # Generar fallback base estructurado
        if intent in {Intent.FEATURES, Intent.WARRANTY} and not multiple:
            product = shown_products[0]
            if intent == Intent.WARRANTY:
                detail = str(product.get("garantia") or "Garantía no informada; confirma con la tienda.")
                resolved = bool(product.get("garantia"))
                fallback_msg = f"*{summaries[0].name}* tiene {detail}. ¡Recuerda que la garantía te protege en caso de fallas de fábrica! 🛡️"
            else:
                detail = self._product_summary(product) or "Ficha técnica no informada."
                resolved = detail != "Ficha técnica no informada."
                fallback_msg = f"*{summaries[0].name}*: {detail}. ¿Te interesa ver el precio o consultar disponibilidad?"
        elif intent == Intent.AVAILABILITY and not multiple:
            stock = summaries[0].stock
            if stock is not None and stock > 0:
                fallback_msg = f"¡Sí! *{summaries[0].name}* está disponible — Stock registrado: {stock} unidades. ¿Te gustaría conocer el precio? 🎮"
                resolved = True
            elif stock == 0:
                fallback_msg = f"Lo siento, *{summaries[0].name}* está agotado por el momento. ¿Quieres que te muestre opciones similares?"
                resolved = True
            else:
                fallback_msg = f"El stock de *{summaries[0].name}* no está registrado en este momento. Te recomiendo confirmar con la tienda. ¿Puedo ayudarte con algo más?"
                resolved = False
        elif intent == Intent.PRICE and not multiple:
            price = summaries[0].price
            if price is not None:
                fallback_msg = f"*{summaries[0].name}* tiene un precio de S/ {price:,.2f}. ¡Excelente opción! ¿Quieres ver las características o consultar disponibilidad? 🛒"
                resolved = True
            else:
                fallback_msg = f"El precio de *{summaries[0].name}* no está registrado. Te recomiendo consultar directamente con la tienda para el precio actualizado."
                resolved = False
        else:
            labels = {
                Intent.PRICE: "Aquí tienes los precios disponibles. ¿Alguno te llama la atención? 💰",
                Intent.AVAILABILITY: "Te muestro las opciones disponibles. ¿Cuál te interesa? 🎮",
                Intent.FEATURES: "Aquí están las fichas técnicas. ¿Quieres saber más sobre alguno? 🔧",
                Intent.WARRANTY: "Selecciona un producto para consultar su garantía. 🛡️",
                Intent.PRODUCT_SEARCH: "Encontré estas opciones para ti. ¿Cuál te llama más la atención? 👀",
            }
            count = len(summaries)
            fallback_msg = f"Encontré {count} {'opción' if count == 1 else 'opciones'}. {labels.get(intent, 'Elige una para más detalles.')}"
            resolved = len(products) == 1 and intent == Intent.PRODUCT_SEARCH
            if len(products) > 5:
                fallback_msg += " Mostrando las primeras 5; indícame marca o modelo para afinar la búsqueda."
                resolved = False

        # Intentar síntesis en lenguaje natural humano con Gemini
        natural_msg = await self._synthesize_llm_response(
            user_message=message,
            intent=intent.value,
            products=shown_products,
            history=history,
            include_pantalla=True,
        )

        final_message = natural_msg or fallback_msg
        return ChatResponse(
            message=final_message,
            intent=intent.value,
            resolved=resolved,
            products=summaries,
            quick_replies=self._generate_quick_replies(intent, bool(summaries)),
        )

    # ─── Comparación de productos ──────────────────────────────────────────────

    async def _compare_products(
        self,
        message: str,
        history: list[dict] | None = None,
        session_id: str | None = None,
    ) -> ChatResponse:
        # Buscamos términos potenciales de los 2 productos dividiendo por vs o y
        clean = normalize_search(message)
        parts = re.split(r"\b(?:vs|versus|o|y|e)\b", clean)
        candidates = []
        catalog_ok = True
        for part in parts:
            q = self.intent_service.extract_product_query(part)
            if q:
                found, ok = self._safe_search_products(ProductFilters(texto=q))
                catalog_ok = catalog_ok and ok
                if found and found[0] not in candidates:
                    candidates.append(found[0])

        if not candidates and catalog_ok:
            # Intentamos buscar todos los productos coincidentes con la consulta completa
            full_query = self.intent_service.extract_product_query(message)
            if full_query:
                found, catalog_ok = self._safe_search_products(ProductFilters(texto=full_query))
                candidates = found[:2]

        if session_id and candidates:
            self.context_service.set_last_products(session_id, candidates)
        summaries = [self._to_product_summary(p) for p in candidates]

        # Si hay 0 productos concretos, consultar primero si aplica asesor técnico (ej. IPS vs VA, DDR4 vs DDR5)
        if not candidates and self.hardware_advisor.is_technical_or_hardware_query(message):
            full_catalog, _ = self._safe_search_products(ProductFilters()) if catalog_ok else ([], False)
            adv = self.hardware_advisor.advise(message, full_catalog, history=history)
            if adv is not None:
                adv_msg, adv_prods = adv
                adv_summaries = [self._to_product_summary(p) for p in adv_prods]
                if session_id and adv_prods:
                    self.context_service.set_last_products(session_id, adv_prods)
                return ChatResponse(
                    message=adv_msg,
                    intent=Intent.COMPARISON.value,
                    resolved=True,
                    products=adv_summaries,
                    quick_replies=self._generate_quick_replies(Intent.COMPARISON, bool(adv_summaries)),
                )

        if len(summaries) >= 2:
            fallback_msg = (
                f"Comparativa entre opciones: encontré {len(summaries)} productos para comparar. "
                "Revisa sus fichas y precios a continuación para ver cuál se ajusta mejor a tus necesidades 🎮."
            )
            natural_msg = await self._synthesize_llm_response(
                user_message=message,
                intent=Intent.COMPARISON.value,
                products=candidates,
                history=history,
            )
        else:
            if summaries:
                p0 = summaries[0]
                pr = f" (S/ {p0.price:,.2f})" if p0.price is not None else ""
                fallback_msg = (
                    f"En nuestro catálogo actual encontré **{p0.name}**{pr}; "
                    "el otro modelo consultado no figura registrado en tienda en este momento. "
                    "¿Deseas consultar opciones similares o hablar con un asesor?"
                )
            else:
                fallback_msg = (
                    "No encontré ambos modelos registrados en nuestro catálogo actual para compararlos con precio de tienda. "
                    "¿Deseas que busque opciones similares por categoría o presupuesto?"
                )

            natural_msg = None
            if hasattr(self.llm_service, "answer_customer_query"):
                try:
                    ai_call = self.llm_service.answer_customer_query(
                        user_message=(
                            f"El cliente pide comparar: '{message}'. "
                            "Explica brevemente las diferencias técnicas reales entre los modelos que menciona y cuál conviene según el uso. "
                            "Si uno de los modelos no está en los productos de catálogo adjuntos, indícalo con claridad y no inventes su precio ni stock."
                        ),
                        history=history,
                        products_context=candidates,
                    )
                    res = await ai_call if inspect.isawaitable(ai_call) else ai_call
                    natural_msg = res.strip() if isinstance(res, str) and res.strip() else None
                except Exception:
                    natural_msg = None

        final_msg = natural_msg or fallback_msg
        return ChatResponse(
            message=final_msg,
            intent=Intent.COMPARISON.value,
            resolved=bool(natural_msg) or len(summaries) >= 2,
            products=summaries,
            quick_replies=self._generate_quick_replies(Intent.COMPARISON, bool(summaries)),
        )

    # ─── Recomendación de procesadores ─────────────────────────────────────────

    def _recommend_processors(self, message: str, session_id: str | None = None) -> ChatResponse:
        self._ensure_product_service()
        try:
            options = RecommendationService(self.product_service).processor_options(message)
        except Exception as exc:
            logging.getLogger(__name__).warning("Error consultando procesadores en catálogo: %s", exc)
            return ChatResponse(
                message=self._catalog_unavailable_message(),
                intent=Intent.RECOMMENDATION.value,
                resolved=False,
                products=[],
                quick_replies=["📱 Abrir WhatsApp", "🛠️ Arma tu PC"],
            )
        if session_id and options:
            self.context_service.set_last_products(session_id, options)
        summaries = [self._to_product_summary(p) for p in options]
        summaries = [p for p in summaries if p.stock is None or p.stock > 0]
        msg = (
            "¡Claro! Te dejo las mejores opciones de procesadores de nuestro catálogo 🎮 "
            "Para recomendarte el ideal, cuéntame: ¿cuál es tu presupuesto y ya tienes placa madre?"
            if summaries else
            "No encontré procesadores disponibles para esa consulta en este momento. ¿Quieres buscar por otra categoría?"
        )
        return ChatResponse(
            message=msg,
            intent=Intent.RECOMMENDATION.value,
            resolved=False,
            products=summaries,
            quick_replies=["Tengo placa AM4", "Tengo placa LGA1700", "Presupuesto S/ 800", "Presupuesto S/ 1500"],
        )

    # ─── Recomendación sobre productos recién mostrados ────────────────────────

    async def _recommend_between_last_products(
        self,
        message: str,
        session_id: str | None,
        last_products: list[dict],
        history: list[dict] | None = None,
    ) -> ChatResponse:
        """Compara y recomienda entre los productos específicos que el bot acaba de mostrar al usuario."""
        summaries = [self._to_product_summary(p) for p in last_products]

        # Intentar síntesis con Gemini si está configurado
        natural_msg = await self._synthesize_llm_response(
            user_message=f"El cliente pregunta entre los productos que le acabas de mostrar: '{message}'. Recomienda cuál le conviene comparando sus ventajas principales de forma concisa y vendedora.",
            intent="recomendacion",
            products=last_products,
            history=history,
            include_pantalla=True,
            include_summary=True,
        )

        if not natural_msg:
            # Fallback inteligente local
            if len(summaries) >= 2:
                p1, p2 = summaries[0], summaries[1]
                pr1 = f"S/ {p1.price:,.2f}" if p1.price else "precio por confirmar"
                pr2 = f"S/ {p2.price:,.2f}" if p2.price else "precio por confirmar"
                natural_msg = (
                    f"¡Ambas opciones que te mostré son excelentes alternativas! 🎮\n\n"
                    f"• **{p1.name}** ({pr1}): Gran opción si buscas el mejor balance de características y precio.\n"
                    f"• **{p2.name}** ({pr2}): Ideal si se ajusta a tus necesidades específicas o presupuesto.\n\n"
                    f"¿Cuál de las dos opciones te convence más para darte más detalles? 😊"
                )
            elif summaries:
                p = summaries[0]
                pr = f"S/ {p.price:,.2f}" if p.price else ""
                natural_msg = f"¡Te recomiendo totalmente **{p.name}** {pr}! Es una opción muy completa con garantía oficial. ¿Deseas consultar stock o métodos de pago? 🛒"
            else:
                natural_msg = "Ambas son muy buenas opciones de nuestra tienda. ¿Tienes algún presupuesto límite para ayudarte a elegir?"

        return ChatResponse(
            message=natural_msg,
            intent=Intent.RECOMMENDATION.value,
            resolved=True,
            products=summaries,
            quick_replies=["¿Cómo se paga?", "¿Tienen garantía?", "¿Hacen envíos a provincia?"],
        )

    # ─── Parseo de contexto para recomendación ──────────────────────────────────

    @staticmethod
    def _recommendation_choice(message: str) -> str | None:
        text = normalize_search(message)
        # Si el usuario dice "no busco pc ni laptop", "no pc completa", etc., no asociar
        if re.search(
            r"\bno\s+(?:(?:busco|quiero|necesito|pedi|es|estoy\s+pidiendo|hablo|hablando)\b.*)?\b(laptop|pc|computadora)\b",
            text,
        ):
            return None
        laptop = "laptop" in text
        pc = "pc" in text or "computadora" in text
        if laptop and pc:
            return "compare"
        if laptop:
            return "laptop"
        if pc:
            return "pc"
        return None

    @staticmethod
    def _recommendation_budget(message: str) -> int | None:
        text = normalize_search(message)
        clean = re.sub(
            r"\b(?:rtx|gtx|rx|radeon|geforce|tarjeta\s+grafica|tarjeta\s+de\s+video|grafica|gpu)\s*(?:ti|super)?\s*(\d{3,4})\b",
            " ",
            text,
        )
        clean = re.sub(r"\b(?:i[3579]|core|ryzen)\s*[-]?\s*(\d{4,5})\b", " ", clean)
        clean = re.sub(r"\b(\d{2,3})\s*(?:hz|fps|gb|tb|mhz|w|watts?)\b", " ", clean)
        explicit = re.search(
            r"\b(?:s\s*[/.]?\s*|soles?\s*|presupuesto\s*(?:de\s*)?|hasta\s*|maximo\s*(?:de\s*)?|por\s*)(\d{3,6})\b|\b(\d{3,6})\s*(?:soles?|lucas)\b",
            clean,
        )
        if explicit:
            val = explicit.group(1) or explicit.group(2)
            return int(val) if val else None
        if re.fullmatch(r"^\s*(\d{3,6})\s*$", clean):
            return int(clean.strip())
        return None

    @staticmethod
    def _extract_budget_range(message: str) -> tuple[float | None, float | None]:
        text = normalize_search(message)
        range_match = re.search(
            r"\b(?:entre|de|desde)\s*(?:s\s*)?(\d{3,6})\s*(?:y|a|hasta)\s*(?:s\s*)?(\d{3,6})\b",
            text,
        )
        if range_match:
            min_val = float(range_match.group(1))
            max_val = float(range_match.group(2))
            if min_val > max_val:
                min_val, max_val = max_val, min_val
            return min_val, max_val

        max_match = re.search(r"\b(?:hasta|maximo|menor a)\s*(?:s\s*)?(\d{3,6})\b", text)
        if max_match:
            return None, float(max_match.group(1))

        min_match = re.search(r"\b(?:desde|minimo|mayor a)\s*(?:s\s*)?(\d{3,6})\b", text)
        if min_match:
            return float(min_match.group(1)), None

        return None, None

    def _recommend_for_context(self, message: str, session_id: str | None) -> ChatResponse | None:
        current = self.context_service.get_recommendation(session_id)
        choice = self._recommendation_choice(message) or (current.product_choice if current else None)
        budget = self._recommendation_budget(message) or (current.budget if current else None)
        context = self.context_service.update_recommendation(
            session_id, product_choice=choice, budget=budget
        )

        if context.product_choice == "compare":
            return ChatResponse(
                message=(
                    "¡Buena pregunta! 💻🖥️ Para estudiar y trabajar, una laptop te da movilidad total; "
                    "una PC te permite mejorar componentes con más facilidad y suele dar más potencia por el precio. "
                    "¿Cuál prefieres: laptop o PC?"
                ),
                intent=Intent.RECOMMENDATION.value, resolved=False, products=[],
                quick_replies=["Prefiero Laptop", "Prefiero PC Gamer"],
            )
        if not context.product_choice:
            # Si el usuario preguntó por una categoría concreta (monitor, teclado, gpu, etc.),
            # no asumir laptop/pc; permitir que continúe a búsqueda directa en catálogo
            other_cat = re.search(
                r"\b(monitor\w*|pantalla\w*|teclado\w*|mouse|raton\w*|auricular\w*|headset\w*|tarjeta\s+de\s+video|tarjeta\s+grafica|grafica\w*|gpu|rtx\w*|gtx\w*|rx\s*\d+|fuente\w*|memoria\w*|ram|ssd|disco\w*)\b",
                normalize_search(message),
            )
            if other_cat:
                return None
            return ChatResponse(
                message="¡Con gusto te ayudo! ¿Estás buscando laptop o PC? Y si me dices tu presupuesto, puedo afinar las opciones 😊",
                intent=Intent.RECOMMENDATION.value, resolved=False, products=[],
                quick_replies=["Laptop", "PC de escritorio", "Quiero comparar ambas"],
            )
        if context.budget is None:
            return ChatResponse(
                message=f"Perfecto, buscaré la mejor {context.product_choice} para ti 🎯 ¿Cuál es tu presupuesto en soles?",
                intent=Intent.RECOMMENDATION.value, resolved=False, products=[],
                quick_replies=["Hasta S/ 2500", "Hasta S/ 3500", "Más de S/ 4000"],
            )

        category = "laptop" if context.product_choice == "laptop" else "pc"
        p_min, p_max = self._extract_budget_range(message)
        if p_max is None:
            p_max = float(context.budget)

        products, catalog_ok = self._safe_search_products(
            ProductFilters(categoria=category, precio_min=p_min, precio_max=p_max)
        )
        if not catalog_ok:
            return ChatResponse(
                message=self._catalog_unavailable_message(),
                intent=Intent.RECOMMENDATION.value,
                resolved=False,
                products=[],
                quick_replies=["📱 Abrir WhatsApp", "🛠️ Arma tu PC"],
            )
        shown = products[:5]
        if session_id:
            self.context_service.set_last_product_query(session_id, category)
            if shown:
                self.context_service.set_last_products(session_id, shown)
        summaries = [self._to_product_summary(p) for p in shown]
        if not summaries:
            msg = (
                f"Mmm, no encontré {context.product_choice}s dentro de S/ {context.budget:,.0f} en este momento 😕 "
                "¿Quieres ajustar el presupuesto o buscar en otra categoría?"
            )
        else:
            msg = (
                f"¡Aquí tienes las mejores opciones de {context.product_choice} dentro de tu presupuesto! 🚀 "
                "Todas cuentan con garantía. Elige la que más te guste y te cuento más detalles."
            )
        return ChatResponse(
            message=msg,
            intent=Intent.RECOMMENDATION.value,
            resolved=False,
            products=summaries,
            quick_replies=["¿Cómo se paga?", "¿Hacen envíos a provincia?", "¿Tienen garantía?"],
        )

    # ─── Catálogos de PCs Segmentados ──────────────────────────────────────────

    def _get_pcs_by_subcategory(self, subcategory_type: str, limit: int = 10) -> list[dict]:
        all_products, catalog_ok = self._safe_search_products(ProductFilters())
        if not catalog_ok:
            return []
        target = subcategory_type.lower()
        matches = []

        for p in all_products:
            cat = str(p.get("categoria") or "").lower()
            subcat = str(p.get("subcategoria") or "").lower()
            titulo = str(p.get("titulo") or "").lower()

            # Debe ser una PC Completa / ensamble
            is_pc = (
                "pc" in cat or "completa" in cat or "combo" in cat
                or "pc" in subcat or "computadora" in subcat
                or "pc" in titulo or "computadora" in titulo
            )
            if not is_pc:
                continue

            # Descartar partes sueltas si por error vienen catalogadas como pc
            if any(part in titulo for part in ("tarjeta de video", "fuente de poder", "memoria ram", "cooler", "mouse pad", "teclado gamer")):
                if not any(combo in titulo for combo in ("pc gamer", "pc completa", "computadora", "combo")):
                    continue

            if target == "gamer":
                if any(k in subcat for k in ("gamer", "gaming")) or any(k in titulo for k in ("gamer", "gaming", "rtx", "gtx", "rx ")):
                    matches.append(p)
            elif target == "oficina":
                if any(k in subcat for k in ("oficina", "office")) or any(k in titulo for k in ("oficina", "office", "hogar", "estudio", "core i3", "core i5")):
                    matches.append(p)
            elif target == "ingenieria":
                if any(k in subcat for k in ("ingenieria", "ingenierias", "diseno")) or any(k in titulo for k in ("ingenieria", "ingenierias", "render", "3d", "workstation", "ryzen 7", "ryzen 9", "core i7", "core i9")):
                    matches.append(p)

        return matches[:limit]

    def _handle_pc_catalog(self, message: str, session_id: str | None = None) -> ChatResponse:
        norm = normalize_search(message)

        # Detectar si solicitó una subcategoría específica
        is_gamer = bool(re.search(r"\b(gamer\w*|gaming|juegos?|jugar)\b", norm))
        is_oficina = bool(re.search(r"\b(oficina\w*|office|trabajo|ofimatica|estudio|contabilidad)\b", norm))
        is_ingenieria = bool(re.search(r"\b(ingenieria\w*|diseno|arquitectura|autocad|render\w*|solidworks|3d)\b", norm))

        # Si no seleccionó una específica, mostrar el menú con las 3 opciones
        if not (is_gamer or is_oficina or is_ingenieria):
            menu_msg = (
                "¡Excelente elección! 🦅 En **Eagle Gaming** contamos con 3 líneas especializadas de **PCs Completas** ensambladas, testeadas con pruebas de estrés y listas para jugar o trabajar:\n\n"
                "🎮 **1. PC Completa Gamer**: Diseñadas para máximo rendimiento en juegos competitivos y AAA, altas tasas de FPS y tarjetas gráficas dedicadas NVIDIA GeForce RTX / GTX.\n\n"
                "💼 **2. PC Completa Oficina**: Equipos rápidos, confiables y silenciosos para productividad empresarial, teletrabajo, ofimática y multitarea fluida con discos NVMe.\n\n"
                "⚙️ **3. PC Completa Ingeniería**: Ensambles de alto poder de cómputo con procesadores multi-núcleo y abundante memoria para modelado 3D, AutoCAD, Revit, SolidWorks y renderizado intensivo.\n\n"
                "¿Cuál de estos catálogos te gustaría explorar? Haz clic en una opción abajo para ver hasta 10 de nuestras mejores configuraciones:"
            )
            return ChatResponse(
                message=menu_msg,
                intent=Intent.PC_CATALOG.value,
                resolved=False,
                products=[],
                quick_replies=["🎮 PC Completa Gamer", "💼 PC Completa Oficina", "⚙️ PC Completa Ingeniería"],
            )

        # Subcategoría específica
        if is_gamer:
            subcat_key = "gamer"
            category_title = "PC Completa Gamer"
            icon = "🎮🔥"
            desc = "configuraciones optimizadas para jugar al máximo nivel con alta tasa de cuadros y gráficos dedicados."
            switch_replies = ["💼 Ver PCs de Oficina", "⚙️ Ver PCs de Ingeniería", "🛠️ Arma tu PC", "Hablar con asesor"]
        elif is_oficina:
            subcat_key = "oficina"
            category_title = "PC Completa Oficina"
            icon = "💼⚡"
            desc = "equipos confiables, rápidos y eficientes para oficina, tareas administrativas y trabajo diario."
            switch_replies = ["🎮 Ver PCs Gamer", "⚙️ Ver PCs de Ingeniería", "🛠️ Arma tu PC", "Hablar con asesor"]
        else:
            subcat_key = "ingenieria"
            category_title = "PC Completa Ingeniería y Diseño"
            icon = "⚙️📐"
            desc = "ensambles de alto rendimiento para modelado 3D, arquitectura, cálculo y renderizado intensivo."
            switch_replies = ["🎮 Ver PCs Gamer", "💼 Ver PCs de Oficina", "🛠️ Arma tu PC", "Hablar con asesor"]

        products = self._get_pcs_by_subcategory(subcat_key, limit=10)
        summaries = [self._to_product_summary(p) for p in products]

        if session_id and products:
            self.context_service.set_last_products(session_id, products)

        count = len(summaries)
        if count > 0:
            header_msg = (
                f"¡Aquí tienes nuestro catálogo de **{category_title}**! {icon}\n\n"
                f"Encontré {count} opciones destacadas de {desc} Todas cuentan con garantía oficial de Eagle Gaming y componentes certificados.\n\n"
                f"👉 Haz clic en **\"Ver Ficha Técnica\"** en cualquiera de las opciones para ver sus componentes al detalle o comprarla directamente en la web."
            )
        else:
            header_msg = (
                f"Por el momento no contamos con stock inmediato registrado para **{category_title}**, pero podemos cotizarte y ensamblarte una a tu medida en nuestra sección **Arma tu PC** o comunicarte con un asesor."
            )

        return ChatResponse(
            message=header_msg,
            intent=Intent.PC_CATALOG.value,
            resolved=count > 0,
            products=summaries,
            quick_replies=switch_replies,
        )

    # ─── Proceso principal ──────────────────────────────────────────────────────

    async def process_message(
        self,
        message: str,
        session_id: str | None = None,
        user_id: str | None = None,
    ) -> ChatResponse:
        import time
        start_time = time.perf_counter()

        clean_message = message.strip()

        if not clean_message:
            raise ValueError("El mensaje no puede estar vacío.")

        # ── 0. Bloqueo de prompt injection ────────────────────────────────────
        if self.intent_service.is_injection_attempt(clean_message):
            injection_resp = ChatResponse(
                message=(
                    "Soy A.E.G.I.S., especialista de Eagle Gaming 🦅 Solo puedo ayudarte con "
                    "hardware, precios, stock y envíos de nuestra tienda. ¿Qué equipo estás buscando armar?"
                ),
                intent=Intent.UNKNOWN.value,
                resolved=False,
                products=[],
                quick_replies=["Laptops", "PCs Armadas", "Monitores", "Componentes"],
            )
            self._save_turn_to_db(session_id, clean_message, injection_resp, start_time, user_id)
            return injection_resp

        # Recuperar historial para contexto
        history = [
            {"role": t.role, "text": t.text}
            for t in self.context_service.get_history(session_id)
        ]

        # Registrar el mensaje del usuario
        self.context_service.add_turn(session_id, "user", clean_message)

        # ── 1. Información comercial ───────────────────────────────────────────
        commercial_answer = self.commercial_service.answer(clean_message)
        if commercial_answer is not None:
            self.context_service.add_turn(session_id, "assistant", commercial_answer.message)
            resp = ChatResponse(
                message=commercial_answer.message,
                intent=Intent.COMMERCIAL_INFO.value,
                resolved=commercial_answer.resolved,
                products=[],
                quick_replies=self._generate_quick_replies(Intent.COMMERCIAL_INFO, False),
            )
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 2. Fuera de ámbito ─────────────────────────────────────────────────
        if self.intent_service.is_out_of_scope(clean_message):
            self.context_service.add_turn(session_id, "assistant", self.OUT_OF_SCOPE_MESSAGE)
            resp = ChatResponse(
                message=self.OUT_OF_SCOPE_MESSAGE,
                intent=Intent.UNKNOWN.value,
                resolved=False,
                products=[],
                quick_replies=["Laptops", "PCs Armadas", "Monitores", "Componentes"],
            )
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 3. Detectar intención ──────────────────────────────────────────────
        intent = self.intent_service.detect_intent(clean_message)
        current_context = self.context_service.get_recommendation(session_id)

        # ── 3a. Armar PC → redirige a la sección del sitio ────────────────────
        if intent == Intent.BUILD_PC:
            build_url = settings.BUILD_PC_URL
            build_msg = (
                f"¡Genial! 🛠️ Tenemos una sección especial para que armes tu PC ideal a tu medida:\n\n"
                f"👉 [Abrir sección 'Arma tu PC']({build_url})\n\n"
                f"Allí podrás elegir componentes compatibles, ver precios en tiempo real y armar tu presupuesto paso a paso. "
                f"¿Te ayudo también a revisar el precio o características de algún componente en particular? 😊"
            )
            self.context_service.add_turn(session_id, "assistant", build_msg)
            resp = ChatResponse(
                message=build_msg,
                intent=Intent.BUILD_PC.value,
                resolved=True,
                products=[],
                quick_replies=["👉 Ir a Arma tu PC", "Ver procesadores", "Ver tarjetas de video", "Ver memorias RAM"],
            )
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 3b. Catálogos de PCs (Gamer, Oficina, Ingeniería) ─────────────────
        if intent == Intent.PC_CATALOG:
            resp = self._handle_pc_catalog(clean_message, session_id=session_id)
            self.context_service.add_turn(session_id, "assistant", resp.message)
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 3c. Asesor humano / Derivación al personal (WhatsApp) ──────────────
        if intent == Intent.HUMAN_SUPPORT:
            phone = settings.WHATSAPP_NUMBER
            display_phone = self._format_whatsapp_display(phone)
            reason = self.intent_service.classify_human_support_reason(clean_message)

            if reason == "reclamo":
                wa_text = quote("Hola Eagle Gaming Perú, necesito comunicarme con atención al cliente sobre un reclamo/soporte de mi compra.")
                wa_link = f"https://wa.me/{phone}?text={wa_text}"
                support_msg = (
                    "Lamentamos mucho cualquier inconveniente con tu producto o compra 🛡️. En Eagle Gaming la satisfacción y tranquilidad de nuestros clientes es nuestra prioridad absoluta.\n\n"
                    "Para darte una solución rápida, personalizada y gestionar tu caso con nuestro equipo de postventa y soporte técnico, por favor comunícate a nuestro canal oficial de WhatsApp:\n\n"
                    f"📱 **WhatsApp Oficial de Atención:** [Contactar al {display_phone}]({wa_link})\n"
                    "🕒 **Horario de atención:** Lunes a Sábado de 9:00 am a 7:00 pm.\n\n"
                    "Por favor ten a la mano tu número de comprobante o pedido para atenderte al instante."
                )
                quick_replies = ["📱 Abrir WhatsApp", "🎮 Catálogos de PCs", "🛠️ Arma tu PC", "Ver garantía"]
            elif reason == "negociacion":
                wa_text = quote("Hola Eagle Gaming Perú, quisiera solicitar una cotización por mayor / negociación especial para mi empresa o proyecto.")
                wa_link = f"https://wa.me/{phone}?text={wa_text}"
                support_msg = (
                    "¡Excelente! Para compras por volumen, cotizaciones corporativas o negociaciones de precios especiales para empresas y proyectos 💼, nuestro equipo de **Ventas Corporativas** te brindará atención personalizada y precios preferenciales.\n\n"
                    "Escríbenos directamente vía WhatsApp:\n\n"
                    f"📱 **WhatsApp Ventas Corporativas:** [Contactar al {display_phone}]({wa_link})\n"
                    "🕒 **Horario de atención:** Lunes a Sábado de 9:00 am a 7:00 pm.\n\n"
                    "Envíanos la lista de componentes o equipos requeridos y te prepararemos una proforma formal de inmediato."
                )
                quick_replies = ["📱 Abrir WhatsApp", "🎮 Ver PCs Gamer", "💼 Ver PCs Oficina", "⚙️ Ver PCs Ingeniería"]
            else:
                wa_text = quote("Hola Eagle Gaming Perú, estuve consultando en la web y deseo comunicarme con un asesor para más información personalizada.")
                wa_link = f"https://wa.me/{phone}?text={wa_text}"
                support_msg = (
                    "¡Con gusto te comunico con un asesor humano! 👨‍💻💬\n\n"
                    "Si deseas atención personalizada, resolver dudas avanzadas sobre tu compra o coordinar un pedido especial, escríbenos a nuestro WhatsApp oficial:\n\n"
                    f"📱 **WhatsApp Oficial:** [Iniciar chat al {display_phone}]({wa_link})\n"
                    "🕒 **Horario de atención:** Lunes a Sábado de 9:00 am a 7:00 pm.\n\n"
                    "¿O prefieres que te ayude a buscar algún producto en la web mientras tanto? 😊"
                )
                quick_replies = ["📱 Abrir WhatsApp", "🎮 Catálogos de PCs", "🛠️ Arma tu PC", "📦 Envíos y Garantía"]

            self.context_service.add_turn(session_id, "assistant", support_msg)
            resp = ChatResponse(
                message=support_msg,
                intent=Intent.HUMAN_SUPPORT.value,
                resolved=True,
                products=[],
                quick_replies=quick_replies,
            )
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 3d. Recomendación o comparativa de productos recién mostrados ─────
        last_products = self.context_service.get_last_products(session_id)
        is_follow_up = bool(re.search(
            r"\b(de\s+(?:esos|estos|ellos)|cual\s+(?:me\s+)?(?:recomiendas|conviene|es\s+mejor)|cual\s+elijo|entre\s+(?:esos|estos)|diferencia\s+entre\s+(?:esos|estos))\b",
            normalize_search(clean_message),
        ))
        if last_products and (
            is_follow_up
            or (
                intent == Intent.RECOMMENDATION
                and not self._recommendation_choice(clean_message)
                and not self.intent_service.extract_product_query(clean_message)
                and self._recommendation_budget(clean_message) is None
            )
        ):
            resp = await self._recommend_between_last_products(clean_message, session_id, last_products, history=history)
            self.context_service.add_turn(session_id, "assistant", resp.message)
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        if intent == Intent.COMPARISON:
            resp = await self._compare_products(clean_message, history=history, session_id=session_id)
            self.context_service.add_turn(session_id, "assistant", resp.message)
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 3e. Asesoramiento técnico / compatibilidad ────────────────────────
        # No intercepta consultas directas de precio/stock/garantía ni flujos activos de laptop/PC.
        _in_rec_flow = bool(current_context and current_context.product_choice)
        _is_direct_catalog_lookup = intent in {Intent.PRICE, Intent.AVAILABILITY, Intent.WARRANTY}
        if (
            not _in_rec_flow
            and not _is_direct_catalog_lookup
            and self.hardware_advisor.is_technical_or_hardware_query(clean_message)
        ):
            catalog, _ = self._safe_search_products(ProductFilters())
            result = self.hardware_advisor.advise(clean_message, catalog, history=history)
            if result is not None:
                adv_msg, adv_prods = result
                summaries = [self._to_product_summary(p) for p in adv_prods]
                if session_id and adv_prods:
                    self.context_service.set_last_products(session_id, adv_prods)
                self.context_service.add_turn(session_id, "assistant", adv_msg)
                resp = ChatResponse(
                    message=adv_msg,
                    intent=Intent.RECOMMENDATION.value,
                    resolved=True,
                    products=summaries,
                    quick_replies=["¿Cuánto cuesta?", "¿Tienen stock?", "¿Tiene garantía?", "Hablar con asesor"],
                )
                self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
                return resp

        # ── 3f. Procesadores específicos ──────────────────────────────────────
        if is_processor_request(clean_message) and (
            intent in {Intent.RECOMMENDATION, Intent.PRODUCT_SEARCH, Intent.UNKNOWN}
            or re.search(r'\b(juego\w*|jugar|gaming|gamer|software|trabajo|estudio)\b', clean_message.lower())
        ):
            resp = self._recommend_processors(clean_message, session_id=session_id)
            self.context_service.add_turn(session_id, "assistant", resp.message)
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 3g. Recomendaciones contextuales de laptops/PCs ───────────────────
        _awaiting_rec_answer = bool(
            current_context
            and (
                (current_context.product_choice == "compare" and self._recommendation_choice(clean_message) in {"laptop", "pc"})
                or (current_context.product_choice is not None and current_context.budget is None and self._recommendation_budget(clean_message) is not None)
                or (current_context.product_choice is None and current_context.budget is not None and self._recommendation_choice(clean_message) is not None)
            )
        )
        if intent == Intent.RECOMMENDATION or (
            _awaiting_rec_answer
            and intent not in {Intent.PRICE, Intent.AVAILABILITY, Intent.WARRANTY, Intent.FEATURES}
        ):
            resp = self._recommend_for_context(clean_message, session_id)
            if resp is not None:
                self.context_service.add_turn(session_id, "assistant", resp.message)
                self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
                return resp

        # ── 4. Gemini para intenciones desconocidas (con historial) ───────────
        interpretation = (
            await self.llm_service.interpret(clean_message, history=history)
            if intent == Intent.UNKNOWN
            else None
        )
        query = None
        if interpretation is not None:
            intent = interpretation.intent
            query = interpretation.query.strip()

        if intent in {Intent.PRICE, Intent.AVAILABILITY, Intent.FEATURES, Intent.WARRANTY, Intent.PRODUCT_SEARCH, Intent.RECOMMENDATION}:
            resp = await self._catalog_response(
                clean_message, intent, query, history=history, session_id=session_id
            )
            self.context_service.add_turn(session_id, "assistant", resp.message)
            self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
            return resp

        # ── 5. Gemini conversacional para UNKNOWN (A.E.G.I.S. responde cualquier duda) ─
        if intent == Intent.UNKNOWN:
            last_prods = self.context_service.get_last_products(session_id)
            try:
                ai_resp = await self.llm_service.answer_customer_query(
                    user_message=clean_message,
                    history=history,
                    products_context=last_prods or [],
                )
                if ai_resp:
                    self.context_service.add_turn(session_id, "assistant", ai_resp)
                    resp = ChatResponse(
                        message=ai_resp,
                        intent=Intent.UNKNOWN.value,
                        resolved=True,
                        products=[],
                        quick_replies=["Ver productos", "Hablar con asesor", "Laptops", "PCs Armadas"],
                    )
                    self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
                    return resp
            except Exception:
                pass

        # ── 6. Respuestas por defecto ──────────────────────────────────────────
        responses = {
            Intent.GREETING: (
                "¡Qué tal gamer! 🦅 Soy A.E.G.I.S., especialista de hardware de Eagle Gaming. "
                "¿Estás buscando armar una PC, cotizar una laptop, monitor, tarjeta gráfica u otro componente? ¡Dime qué necesitas y te ayudo al toque!"
            ),
            Intent.RECOMMENDATION: (
                "¡Claro! Para recomendarte lo mejor, cuéntame: ¿para qué usarás el equipo y cuál es tu presupuesto? 😊"
            ),
            Intent.UNKNOWN: self.OUT_OF_SCOPE_MESSAGE,
            Intent.PRICE: "¿De qué producto quieres saber el precio? Indícame la marca o modelo 😊",
            Intent.AVAILABILITY: "¿De qué producto quieres saber el stock? Dime la marca o modelo.",
            Intent.FEATURES: "¿De qué producto quieres conocer las características? Indícame la marca o modelo.",
            Intent.WARRANTY: "¿De qué producto quieres saber la garantía? Dime la marca o modelo.",
            Intent.PRODUCT_SEARCH: "¿Qué producto estás buscando? Dime la marca, modelo o categoría.",
        }
        msg = responses.get(intent, self.OUT_OF_SCOPE_MESSAGE)
        self.context_service.add_turn(session_id, "assistant", msg)
        resp = ChatResponse(
            message=msg,
            intent=intent.value,
            resolved=intent == Intent.GREETING,
            products=[],
            quick_replies=self._generate_quick_replies(intent, False),
        )
        self._save_turn_to_db(session_id, clean_message, resp, start_time, user_id)
        return resp


    def _save_turn_to_db(
        self,
        session_id: str | None,
        user_message: str,
        response: ChatResponse,
        start_time: float,
        user_id: str | None = None,
    ) -> None:
        import time
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        response.response_time_ms = elapsed_ms

        if not session_id or not self.conversation_repo:
            return
        try:
            prod_dicts = [p.model_dump() for p in response.products] if response.products else []
            self.conversation_repo.save_message(
                session_id=session_id,
                user_message=user_message,
                assistant_message=response.message,
                intent=response.intent,
                resolved=response.resolved,
                products=prod_dicts,
                response_time_ms=elapsed_ms,
                user_id=user_id,
            )
        except Exception:
            pass
