

def sanitize_text(text: str) -> str:
    """Repair valid surrogate pairs, replace lone surrogates with U+FFFD."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")