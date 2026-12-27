"""Verbatim quotes in the texts of people."""


# Перенос строки и отступ цитату не меняют.
def plain(text: str) -> str:
    """Returns a text without extra spaces and line breaks."""
    return " ".join(text.split())


def quoted(quote: str, text: str) -> bool:
    """Tells whether a text has a quote that is not empty."""
    return bool(plain(quote)) and plain(quote) in plain(text)


def lines(text: str) -> list[str]:
    """Returns the lines of a text that are not empty."""
    return [plain(line) for line in text.splitlines() if line.strip()]
