"""Print a neutral opening link for the user to open in ChatGPT."""
import json
import secrets
import sys
from urllib.parse import urlencode


def main():
    if len(sys.argv) != 1:
        raise SystemExit("Run without arguments. A neutral greeting is generated locally.")
    greeting = "Hi WPCHAT-" + secrets.token_hex(6)
    query = urlencode({"q": greeting, "hints": "search", "ref": "ext"})
    print(json.dumps({"opening_text": greeting, "url": "https://chatgpt.com/?" + query}))


if __name__ == "__main__":
    main()
