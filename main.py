if __name__ == "__main__":
    import os
    from pathlib import Path

    import uvicorn
    from dotenv import load_dotenv

    load_dotenv(dotenv_path=Path(".env"))

    uvicorn.run(
        "app:app",
        host=os.environ.get("INGESTION_HOST", "localhost"),
        port=int(os.environ.get("INGESTION_PORT", 8000)),
        reload=(os.environ.get("RELOAD_APP", "true").lower() == "true"),
    )
