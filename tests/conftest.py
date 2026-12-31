"""Shared test settings. The server reads its config at import time, so set it first."""

import os

os.environ.setdefault("PLATFORM_API_KEY", "testkey123")
os.environ.setdefault("PLATFORM_PROJECT_ID", "3fa85f64-5717-4562-b3fc-2c963f66afa6")
os.environ.setdefault("PLATFORM_USER_ID", "3fa85f64-5717-4562-b3fc-2c963f66afa6")
