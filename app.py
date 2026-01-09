import logging
import uuid
from logging import getLogger
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from python_utils.configs.mongo_config import (
    CollectionConfig as LibraryCollectionConfig,
)
from python_utils.configs.mongo_config import DatabaseConfig as LibraryDatabaseConfig
from python_utils.configs.mongo_config import (
    get_database_config,
    get_library_collection_config,
)
from python_utils.configs.rendering_config import (
    RenderingDetailsConfig,
    get_rendering_details_config,
)
from python_utils.configs.s3_config import S3BucketConfig, get_s3_bucket_config
from python_utils.configs.weaviate_config import VectorConfig, get_vector_config
from python_utils.errors import AppError, log_and_raise
from python_utils.model_schemas.files import UploadFile, UploadFiles

from orchestration_handlers import handle_file_rendering, handle_file_storage

logger = getLogger(__name__)
logger.setLevel(logging.INFO)

if not any(isinstance(hndlr, logging.StreamHandler) for hndlr in logger.handlers):
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    )
    logger.addHandler(handler)


app = FastAPI()

# pylint: disable=broad-exception-caught
# pylint: disable=logging-fstring-interpolation


@app.get("/ping")
def get_ping() -> str:
    """Liveliness validation endpoint"""
    return "pong"


@app.post("/asset/upload")
async def handle_asset_upload_files(
    asset_upload_files: UploadFiles,
    library_database_config: LibraryDatabaseConfig = Depends(get_database_config),
    library_collection_config: LibraryCollectionConfig = Depends(
        get_library_collection_config
    ),
    s3_bucket_config: S3BucketConfig = Depends(get_s3_bucket_config),
    rendering_details_config: RenderingDetailsConfig = Depends(
        get_rendering_details_config
    ),
    weaviate_vector_config: VectorConfig = Depends(get_vector_config),
) -> Dict[str, Any]:
    """Trigger the asset ingestion pipeline with specified processing configs"""
    logger.info(
        f"Handling asset upload request process started (number of files to process: {len(asset_upload_files.upload_files)})"
    )

    processing_summary: List[Dict[str, Any]] = []

    try:
        ############################################################################################

        ### 1. Handle storage file (LIBRARY, STORAGE)

        ############################################################################################

        # Create a global uuid
        file_uid: str = str(uuid.uuid4())
        logger.info(f"File UID: {file_uid}")

        usda_upload_file: UploadFile = asset_upload_files.upload_files[0]

        logger.info(
            f"Handle asset upload request request started ({file_uid=}, filename={usda_upload_file.file_upload.file_details.filename})"
        )

        summary: Dict[str, Any] = {"actions": []}

        # NOTE: Initialises asset metadata document in library
        # NOTE: Uploads asset files to storage
        # NOTE: Updates asset data in library
        handle_file_storage(
            file_uid=file_uid,
            upload_files=asset_upload_files,
            summary=summary,
            library_database_config=library_database_config,
            library_collection_config=library_collection_config,
            s3_bucket_config=s3_bucket_config,
            logger=logger,
        )

        ############################################################################################

        ### 2. Handle rendering file (RENDERING, LIBRARY, STORAGE, VECTORS)

        ############################################################################################

        # NOTE: Sends asset files to rendering, and receives rendering images and asset metadata
        # NOTE: Sends asset metadata to library
        # NOTE: Uploads rendering images to storage
        # NOTE: Embeds asset images in vector database
        # NOTE: Updates asset metadata in library (has embedding)
        handle_file_rendering(
            uid=file_uid,
            upload_files=asset_upload_files,
            summary=summary,
            library_database_config=library_database_config,
            library_collection_config=library_collection_config,
            s3_bucket_config=s3_bucket_config,
            rendering_details_config=rendering_details_config,
            weaviate_vector_config=weaviate_vector_config,
            logger=logger,
        )

        processing_summary.append(summary)

        logger.info(
            f"Handling asset upload request process successfully completed (number of files processed: {len(asset_upload_files.upload_files)})"
        )

        return {
            "uid": file_uid,
            "message": "File processed",
            "summary": processing_summary,
        }

    except AppError as e:
        return log_and_raise(error=e)

    except Exception as e:
        return log_and_raise(error=e)
