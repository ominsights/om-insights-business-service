"""Business Service use-case layer.

Import concrete services from their owning domain package. The root package is
only a marker so agents do not treat it as an outdated export registry.

Mental model: services tell the product story. They decide what should happen,
then ask repositories for data and adapters for outside-world calls. They should
not import FastAPI, open Mongo collections directly, create SDK clients, or call
`get_container()` from inside business methods.

New generic services go in the closest package: `identity`, `business_profile`,
`documents`, `tools`, `chat_sessions`, `knowledge_base`, `ask_ai`, `platform_admin`,
or `billing_entitlements`. Vertical services go under `services.verticals.{domain}`.
"""
