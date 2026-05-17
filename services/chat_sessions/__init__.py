"""Chat session and turn-signal services.

Session services own stored conversation metadata and messages, with strict
business/user ownership checks. Turn-signal services own internal analytics
events around query behavior.

Do not put live CE query execution here; that belongs in `services.ask_ai`.
"""
