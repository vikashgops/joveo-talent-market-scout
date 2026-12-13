"""Vercel entry point.

The app itself is unchanged: this file exists only because a serverless host looks
for an ASGI ``app`` under ``api/``. Everything that matters lives in ``app/``.
"""
from app.main import app  # noqa: F401  (re-exported for the platform)
