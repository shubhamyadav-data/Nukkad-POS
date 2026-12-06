"""Small display helpers for the counter's menu: category icons and how the tabs wrap."""

# First match wins, so the more specific words come first ("fruit shake" before "shake").
_ICON_KEYWORDS = [
    ("hot brew", "☕"),
    ("cold brew", "🥤"),
    ("sandwich", "🥪"),
    ("juice", "🍊"),
    ("fruit shake", "🍌"),
    ("shake", "🍓"),
    ("tea", "🍹"),
    ("soda", "🍋"),
    ("coffee", "☕"),
    ("dessert", "🍰"),
    ("cake", "🍰"),
    ("pizza", "🍕"),
    ("pasta", "🍝"),
    ("burger", "🍔"),
    ("fries", "🍟"),
    ("snack", "🍟"),
]
DEFAULT_ICON = "🍽️"


def category_icon(category: str) -> str:
    """An emoji for a category name. New categories get a sensible one without any code change."""
    name = (category or "").casefold()
    for keyword, icon in _ICON_KEYWORDS:
        if keyword in name:
            return icon
    return DEFAULT_ICON


def tab_rows(names: list, per_row: int = 4, single_row_max: int = 5) -> list:
    """
    Split category tabs into rows. Up to `single_row_max` tabs stay on one row
    (the original look); more than that wrap into rows of `per_row`, because
    seven tabs squeezed into one row are too small to tap.
    """
    names = list(names)
    if len(names) <= single_row_max:
        return [names] if names else []
    return [names[i:i + per_row] for i in range(0, len(names), per_row)]
