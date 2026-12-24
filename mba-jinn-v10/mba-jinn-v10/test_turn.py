import sys
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from main import init_context, handle_turn

ctx = init_context()
print("Context initialized.")
reply = handle_turn("what time is it", ctx)
print("Turn Reply:", reply)
