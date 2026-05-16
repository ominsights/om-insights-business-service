"""Pure Legal business policies shared by routes, services, and adapters.

Policy modules must stay I/O-free: no repositories, providers, settings, or
container imports. This keeps status, lifecycle, and trust rules easy to test.

Policies answer "what does this fact mean?" They should not fetch more facts.
Use them for lifecycle classification, change-signal wording, practitioner
signal detection, provider identity rules, and timeline intelligence.
"""
