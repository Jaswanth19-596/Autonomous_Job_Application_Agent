

def sanitize_text(text: str) -> str:
    """Repair valid surrogate pairs, replace lone surrogates with U+FFFD."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def visible_response_text(content: object) -> str:
    """Return only user-visible text from Chat Completions or Responses content."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""

    text_blocks = []
    for block in content:
        if isinstance(block, dict):
            block_type = block.get("type")
            text = block.get("text")
        else:
            block_type = getattr(block, "type", None)
            text = getattr(block, "text", None)
        if block_type in {"text", "output_text"} and isinstance(text, str):
            text_blocks.append(text)
    return "\n".join(text_blocks)
