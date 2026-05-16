"""Internal slices for the identity authentication service.

`auth_service.py` is the public facade used by routes/container. The files in
this package split the implementation into account, registration, session, token,
and dependency helpers so auth can grow without becoming another god file.

Do not import these internal slices from routes. Add public behavior through the
facade service first.
"""
