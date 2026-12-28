"""Puts the end of a log on the page of a failed run, where it can be read without signing in."""
import sys

text = open(sys.argv[1], encoding="utf-8", errors="replace").read()[-3500:]
print("::error::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
