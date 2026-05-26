import io
import json
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
sys.path.insert(0, "C:/Projects/StreamCut/backend")
from utils.text_formatters import to_unicode_bold

results = {}

# Scenario A: Unicode bold conversion - basic
results["A1_uppercase"] = {
    "input": "HELLO",
    "output": to_unicode_bold("HELLO"),
    "codepoints": [f"U+{ord(c):04X}" for c in to_unicode_bold("HELLO")],
    "expected_codepoints": ["U+1D5DB", "U+1D5D8", "U+1D5DF", "U+1D5DF", "U+1D5E2"],
    "pass": [f"U+{ord(c):04X}" for c in to_unicode_bold("HELLO")]
    == ["U+1D5DB", "U+1D5D8", "U+1D5DF", "U+1D5DF", "U+1D5E2"],
}
results["A2_lowercase"] = {
    "input": "hello",
    "output": to_unicode_bold("hello"),
    "codepoints": [f"U+{ord(c):04X}" for c in to_unicode_bold("hello")],
    "expected_codepoints": ["U+1D5F5", "U+1D5F2", "U+1D5F9", "U+1D5F9", "U+1D5FC"],
    "pass": [f"U+{ord(c):04X}" for c in to_unicode_bold("hello")]
    == ["U+1D5F5", "U+1D5F2", "U+1D5F9", "U+1D5F9", "U+1D5FC"],
}
results["A3_mixed"] = {
    "input": "Top 5",
    "output": to_unicode_bold("Top 5"),
    "codepoints": [f"U+{ord(c):04X}" for c in to_unicode_bold("Top 5")],
    "expected_codepoints": ["U+1D5E7", "U+1D5FC", "U+1D5FD", "U+0020", "U+1D7F1"],
    "pass": [f"U+{ord(c):04X}" for c in to_unicode_bold("Top 5")]
    == ["U+1D5E7", "U+1D5FC", "U+1D5FD", "U+0020", "U+1D7F1"],
}

# Scenario B: Pass-through - punctuation, emoji, accented, Cyrillic
b_input = "café Привет 🔥!"
b_output = to_unicode_bold(b_input)
b_expected = "𝗰𝗮𝗳é Привет 🔥!"
results["B_passthrough"] = {
    "input": b_input,
    "output": b_output,
    "expected": b_expected,
    "pass": b_output == b_expected,
    "note": "Latin letters bolded, accented/Cyrillic/emoji/punctuation pass through unchanged",
}

# Scenario C: Integration - hook + body + footer
hook = "This is shocking"
body = "You will not believe what happened."
footer = "— @channel"
bold_hook = to_unicode_bold(hook)
content = f"{bold_hook}\n\n{body}\n\n{footer}"
expected_content = f"{to_unicode_bold(hook)}\n\n{body}\n\n{footer}"
results["C_integration"] = {
    "hook": hook,
    "bold_hook": bold_hook,
    "body": body,
    "footer": footer,
    "content": content,
    "char_count": len(content),
    "expected_char_count": 65,
    "pass": content == expected_content and len(content) == 65,
}


# Scenario D: Fallback - old content format
def format_post(p):
    hook = p.get("hook")
    body = p.get("body")
    content = p.get("content")
    if hook is not None and body is not None:
        try:
            bold_hook = to_unicode_bold(str(hook).strip())
        except Exception:
            bold_hook = str(hook).strip()
        return f"{bold_hook}\n\n{str(body).strip()}"
    elif hook is not None:
        try:
            return to_unicode_bold(str(hook).strip())
        except Exception:
            return str(hook).strip()
    elif body is not None:
        return str(body).strip()
    elif content is not None:
        return str(content).strip()
    return ""


d_result = format_post({"content": "old format post"})
results["D_fallback"] = {
    "input": {"content": "old format post"},
    "output": d_result,
    "expected": "old format post",
    "pass": d_result == "old format post",
}

# Scenario E: Edge case - hook only (no body)
e_result = format_post({"hook": "Just a hook."})
results["E_hook_only"] = {
    "input": {"hook": "Just a hook."},
    "output": e_result,
    "expected": to_unicode_bold("Just a hook."),
    "no_double_newline": "\n\n" not in e_result,
    "pass": e_result == to_unicode_bold("Just a hook.") and "\n\n" not in e_result,
}

# Scenario F: Edge case - empty/whitespace
f1 = to_unicode_bold("")
f2 = to_unicode_bold("   ")
results["F_empty"] = {
    "empty_input": {"output": repr(f1), "expected": repr(""), "pass": f1 == ""},
    "whitespace_input": {"output": repr(f2), "expected": repr("   "), "pass": f2 == "   "},
}

# Summary
all_pass = (
    all(v["pass"] for k, v in results.items() if k != "F_empty")
    and results["F_empty"]["empty_input"]["pass"]
    and results["F_empty"]["whitespace_input"]["pass"]
)

print(json.dumps(results, ensure_ascii=False, indent=2))
print(f"\nALL PASS: {all_pass}")
