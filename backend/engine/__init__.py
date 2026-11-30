"""Tanish Solar engineering engine.

A standalone, deterministic calculation package. It must not import FastAPI, SQLAlchemy, Google
Cloud or anything from the API (`app`): it takes plain typed inputs and returns plain typed results,
so the same code runs in the API, in the batch job and in tests.
"""

ENGINE_VERSION = "0.1.0"
