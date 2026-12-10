"""Product queries used by the API (req 7: search by name/description, sort by price/popularity)."""
import re
from difflib import get_close_matches

from django.db.models import Q

SORTS = {
    "price_asc": ["price", "id"],
    "price_desc": ["-price", "id"],
    "popularity": ["-popularity", "id"],
}

# Words are split on spaces and commas: "dior sauvage" or "bergamot, vanilla".
TERM_SPLIT = re.compile(r"[\s,;/]+")
MIN_FUZZY_LENGTH = 4  # short words are too ambiguous to auto-correct


def search_terms(q):
    return [t for t in TERM_SPLIT.split((q or "").strip()) if t]


def _term_filter(term):
    """One word may appear in the name, the brand, the description or a scent note."""
    return (
        Q(name__icontains=term) | Q(brand__name__icontains=term)
        | Q(description__icontains=term) | Q(notes__name__icontains=term)
    )


def _vocabulary(queryset):
    """Every word used in product names, brands and notes, for typo correction."""
    words = set()
    for name, brand in queryset.values_list("name", "brand__name"):
        words.update(TERM_SPLIT.split(f"{name} {brand or ''}".lower()))
    from .models import ProductNote

    for note in ProductNote.objects.filter(product__in=queryset).values_list("name", flat=True).distinct():
        words.update(TERM_SPLIT.split(note.lower()))
    return {w for w in words if len(w) >= MIN_FUZZY_LENGTH}


def _closest_word(term, vocabulary):
    match = get_close_matches(term.lower(), vocabulary, n=1, cutoff=0.8)
    return match[0] if match else term


def search_products(queryset, q="", category="", brand="", family=(), sort="popularity"):
    """Out-of-stock products are deliberately kept in the results.

    The search text is split into words; a product must match every word (AND), and each
    word may come from the name, brand, description or notes. So "dior sauvage" and
    "bergamot, vanilla" both work, and a small typo in a word is corrected.

    `family` accepts one name or a list of names; a product must belong to every
    selected family (AND), so each extra family narrows the results.
    """
    terms = search_terms(q)
    if terms:
        base, vocabulary = queryset, None
        for term in terms:
            # A word that matches nothing at all is probably a typo: use the closest known word.
            if len(term) >= MIN_FUZZY_LENGTH and not base.filter(_term_filter(term)).exists():
                if vocabulary is None:
                    vocabulary = _vocabulary(base)
                term = _closest_word(term, vocabulary)
            # Separate filter() calls: each word may match a different note of the same product.
            queryset = queryset.filter(_term_filter(term))
    if category:
        queryset = queryset.filter(category__slug=category)
    if brand:
        queryset = queryset.filter(brand__name=brand)
    families = [family] if isinstance(family, str) else list(family or ())
    for name in filter(None, families):
        queryset = queryset.filter(families__name=name)
    return queryset.order_by(*SORTS.get(sort, SORTS["popularity"])).distinct()


def filter_options():
    """Everything the shop's filter sidebar needs, straight from the database.

    Replaces the frontend's hard-coded mock lists. Only brands/families that have at
    least one active product are listed, each with how many products it has.
    """
    from django.db.models import Count, Q

    from .models import Brand, Category, NoteFamily

    active = Q(products__active=True, products__base_price__gt=0)  # same products as the shop shows
    def rows(model):
        return [
            {"name": row.name, "count": row.n}
            for row in model.objects.annotate(n=Count("products", filter=active)).filter(n__gt=0).order_by("name")
        ]
    return {
        "categories": [
            {"slug": c.slug, "name": c.name, "count": c.n}
            for c in Category.objects.annotate(n=Count("products", filter=active)).order_by("name")
        ],
        "brands": rows(Brand),
        "families": rows(NoteFamily),
    }
