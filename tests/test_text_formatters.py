from utils.text_formatters import to_unicode_bold


def test_uppercase_latin():
    assert to_unicode_bold("HELLO") == "𝗛𝗘𝗟𝗟𝗢"


def test_lowercase_latin():
    assert to_unicode_bold("hello") == "𝗵𝗲𝗹𝗹𝗼"


def test_mixed_case():
    assert to_unicode_bold("Hello World") == "𝗛𝗲𝗹𝗹𝗼 𝗪𝗼𝗿𝗹𝗱"


def test_digits():
    assert to_unicode_bold("Top 5") == "𝗧𝗼𝗽 𝟱"


def test_punctuation_passthrough():
    assert to_unicode_bold("Wow!") == "𝗪𝗼𝘄!"


def test_spaces_passthrough():
    assert to_unicode_bold("A B C") == "𝗔 𝗕 𝗖"


def test_accented_chars_passthrough():
    assert to_unicode_bold("café") == "𝗰𝗮𝗳é"


def test_cyrillic_passthrough():
    assert to_unicode_bold("Привет") == "Привет"


def test_emoji_passthrough():
    assert to_unicode_bold("Hi 🔥") == "𝗛𝗶 🔥"


def test_empty_string():
    assert to_unicode_bold("") == ""


def test_whitespace_only():
    assert to_unicode_bold("   ") == "   "


def test_mixed_content():
    assert to_unicode_bold("Top 5 tips! Check 🔥") == "𝗧𝗼𝗽 𝟱 𝘁𝗶𝗽𝘀! 𝗖𝗵𝗲𝗰𝗸 🔥"
