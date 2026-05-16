"""Legal vertical HTTP route package.

Routes and FastAPI dependencies stay here. Legal workflow implementation is in
the layered vertical namespaces so future domains, such as CA or Medical, can
copy the same shape without bloating API packages.

Mental model: this package checks "is the current business a Legal business?"
and exposes Legal HTTP workflows. Matter decisions, provider sync, readiness
assembly, and order PDF handling live in `services.verticals.legal`; schemas
live in `models.verticals.legal`; persistence lives in `repositories`.
"""
