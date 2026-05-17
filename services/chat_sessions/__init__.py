"""Chat session services.

Session services own stored conversation metadata and messages, with strict
business/user ownership checks.

Do not put live CE query execution here; that belongs in `services.ask_ai`.
"""
