"""Identity services: auth sessions, users, OTP, and registration.

Use this package for user signup, OTP, login/logout, refresh sessions, token
creation, account profile changes, deletion, and the business-registration
transaction that links a user to a business.

Route code should call these services through dependencies. JWT details and
refresh-token persistence stay inside this package and its repositories.
"""
