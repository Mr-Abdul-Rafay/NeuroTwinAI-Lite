"""
scripts/eval_xai.py
-------------------
Root-level wrapper pointing to backend/scripts/eval_xai.py
"""
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
BACKEND_SCRIPT = os.path.join(ROOT_DIR, "backend", "scripts", "eval_xai.py")

if __name__ == "__main__":
    with open(BACKEND_SCRIPT, "r") as f:
        code = f.read()
    exec(compile(code, BACKEND_SCRIPT, "exec"))
