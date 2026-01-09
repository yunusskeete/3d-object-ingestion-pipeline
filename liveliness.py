import os
from typing import List

import requests
from requests import Response

# pylint: disable=broad-exception-caught
# pylint: disable=logging-fstring-interpolation
# pylint: disable=invalid-name


def assert_liveliness():
    liveliness_checks: List[bool] = []

    prefix: str
    for prefix in [
        "LIBRARY",  # External dependency (MongoDB)
        "STORAGE",  # External dependency (LocalStack)
        "RENDERING",
        "INFERENCE",
        "VECTOR",  # External dependency (Weaviate)
        "INGESTION",
    ]:
        PROTOCOL: str = os.environ[f"{prefix}_PROTOCOL"]
        HOST: str = os.environ[f"{prefix}_HOST"]
        PORT: int = int(os.environ[f"{prefix}_PORT"])
        TIMEOUT: int = int(os.environ[f"{prefix}_TIMEOUT"])

        try:
            liveliness_response: Response = requests.get(
                f"{PROTOCOL}://{HOST}:{PORT}/ping",
                timeout=TIMEOUT,
            )

            liveliness_response.raise_for_status()
            assert liveliness_response.json() == "pong"

            liveliness_checks.append(True)

            print(f"{prefix} service is live")

        except Exception:
            liveliness_checks.append(False)

            print(f"{prefix} service is not live")

    assert liveliness_checks and all(liveliness_checks)
