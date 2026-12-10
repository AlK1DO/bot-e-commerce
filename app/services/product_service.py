from app.repositories.product_repository import ProductRepository
from app.domain.product_filters import ProductFilters, parse_number
from app.domain.search_normalizer import matches_search, normalize_search


class ProductService:

    def __init__(self):
        self.repository = ProductRepository()

    def get_product(self, product_id: str):
        product = self.repository.get_by_id(product_id)

        if product is None:
            raise ValueError("Producto no encontrado.")

        return product

    @staticmethod
    def _relevance_score(product: dict, query_terms: list[str]) -> tuple[int, int]:
        """Prioriza coincidencias en categoría/subcategoría y al inicio del título."""
        cat = normalize_search(product.get("categoria"))
        subcat = normalize_search(product.get("subcategoria"))
        title = normalize_search(product.get("titulo"))
        cat_hits = sum(1 for t in query_terms if t in cat or t in subcat)
        title_prefix_hits = sum(1 for t in query_terms if title.startswith(t))
        return (-cat_hits, -title_prefix_hits)

    def search_products(self, filters: ProductFilters):
        products = self.repository.get_all()

        results = []

        for product in products:
            if not self._matches_filters(product, filters):
                continue

            results.append(product)

        if filters.texto and len(results) > 1:
            query_terms = normalize_search(filters.texto).split()
            if query_terms:
                results.sort(key=lambda p: self._relevance_score(p, query_terms))

        return results

    def _matches_filters(
        self,
        product: dict,
        filters: ProductFilters
    ) -> bool:

        if filters.categoria:
            categoria = str(
                product.get("categoria", "")
            ).lower()

            if filters.categoria.lower() not in categoria:
                return False

        if filters.marca:
            marca = str(
                product.get("marca", "")
            ).lower()

            if filters.marca.lower() not in marca:
                return False

        precio = self._parse_price(
            product.get("precio")
        )

        if filters.precio_min is not None:
            if precio is None or precio < filters.precio_min:
                return False

        if filters.precio_max is not None:
            if precio is None or precio > filters.precio_max:
                return False

        if filters.solo_stock:
            stock = self._parse_stock(
                product.get("stock")
            )

            if stock <= 0:
                return False

        if filters.texto and not matches_search(product, filters.texto):
            return False

        return True

    def _parse_price(self, value):
        res = parse_number(value)
        return float(res) if res is not None else None

    def _parse_stock(self, value):
        res = parse_number(value, integer=True)
        return int(res) if res is not None else 0
