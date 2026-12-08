"""Modelo Gemini com retentativa para erros transitórios (429/5xx)."""

from google.adk.models import Gemini
from google.genai import types


def gemini(nome: str) -> Gemini:
    return Gemini(
        model=nome,
        retry_options=types.HttpRetryOptions(
            attempts=5, initial_delay=2.0, max_delay=30.0,
            http_status_codes=[408, 429, 500, 502, 503, 504],
        ),
    )
