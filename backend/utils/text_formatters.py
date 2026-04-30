def to_unicode_bold(text: str) -> str:
    result = []
    for char in text:
        code = ord(char)
        if "A" <= char <= "Z":
            result.append(chr(code + 120211))
        elif "a" <= char <= "z":
            result.append(chr(code + 120205))
        elif "0" <= char <= "9":
            result.append(chr(code + 120764))
        else:
            result.append(char)
    return "".join(result)
