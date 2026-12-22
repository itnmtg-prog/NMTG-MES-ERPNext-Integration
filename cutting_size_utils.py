import re


def normalize_cutting_size(value):
    """
    Canonical NMTG cutting-size format:

        23mm                 -> 23 MM
        23 mm                -> 23 MM
        23 MM                -> 23 MM
        23.0 mm              -> 23 MM
        23.50mm              -> 23.5 MM
        CUTTING SIZE - 23mm  -> 23 MM

    Blank / nan / none / null / '-' -> None.

    Unknown non-standard text is preserved rather than guessed.
    """

    if value is None:
        return None

    s = str(value).replace("\u00a0", " ").strip()

    if not s:
        return None

    if s.lower() in (
        "nan",
        "none",
        "null",
        "nat",
        "-",
    ):
        return None

    s = re.sub(
        r"/\s*nan\s*$",
        "",
        s,
        flags=re.IGNORECASE,
    ).strip()

    patterns = (
        r"^\s*(\d+(?:\.\d+)?)\s*mm\s*$",
        r"^\s*CUTTING\s*SIZE\s*[-:]?\s*"
        r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*$",
        r"^\s*(\d+(?:\.\d+)?)\s*$",
    )

    for pattern in patterns:
        match = re.match(
            pattern,
            s,
            flags=re.IGNORECASE,
        )

        if not match:
            continue

        num = match.group(1)

        if "." in num:
            num = num.rstrip("0").rstrip(".")

        return f"{num} MM"

    return s
