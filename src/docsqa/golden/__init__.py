"""Golden set tooling (Stage 4): schema, corpus-backed resolution, CLI commands.

The golden set lives in eval/golden/{dev,test}.yaml (decision 23). Resolved char
ranges are never stored in the YAML; they are computed from the parsed corpus on
demand (resolve.py).
"""
