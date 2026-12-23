from pydantic_ai import models

# Groq allows only 100 requests a day, so no test, live ones included, may call it by accident.
models.ALLOW_MODEL_REQUESTS = False
