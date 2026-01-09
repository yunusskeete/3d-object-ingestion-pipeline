"""
Orchestration Handlers Module

This module contains functions to handle various file processing tasks such as storage, conversion,
and rendering.

Functions:
    handle_file_storage: Handles the storage of a file by -
                            initialising the asset metadata in the library,
                            uploading the asset file to storage,
                            and updating the asset data in the library.
    handle_file_rendering: Handles the rendering of a file by -
                            sending the asset file to the rendering service,
                            receiving the rendering result,
                            embedding the asset in the vector database,
                            and updating the asset metadata and data in the library.
"""

from logging import Logger, getLogger
from pathlib import Path
from typing import Any, Dict, List, Optional

from python_utils.configs.mongo_config import CollectionConfig, DatabaseConfig
from python_utils.configs.rendering_config import RenderingDetailsConfig
from python_utils.configs.s3_config import S3BucketConfig
from python_utils.configs.weaviate_config import VectorConfig
from python_utils.helpers.mongo import MongoUpdateOperator
from python_utils.helpers.requests.library_service_clients import LibraryServiceClient
from python_utils.helpers.requests.rendering_service_clients import (
    RenderingServiceClient,
)
from python_utils.helpers.requests.storage_service_clients import StorageServiceClient
from python_utils.helpers.requests.vector_service_clients import VectorServiceClient
from python_utils.model_schemas.files import FileDetails, UploadFile, UploadFiles
from python_utils.model_schemas.images import ImageFile
from python_utils.model_schemas.library import (
    Document,
    DocumentData,
    DocumentMetadata,
    DocumentUpdate,
    DocumentUpdatePayload,
    DocumentUpload,
)
from python_utils.model_schemas.rendering import (
    AssetMetadata,
    RenderAssetRequest,
    RenderAssetResponse,
    RenderingDetails,
    ThreeDimensional,
)
from python_utils.model_schemas.storage import (
    S3FileUpload,
    S3ObjectLocation,
    S3UploadResponse,
)
from python_utils.model_schemas.vectors import (
    AssetVectorProperties,
    VectorCollectionAndEmbeddingDetails,
    VectorEmbedImagesRequest,
)

# pylint: disable=logging-fstring-interpolation


def handle_file_storage(
    file_uid: str,
    upload_files: UploadFiles,
    summary: Dict[str, List[Any]],
    library_database_config: DatabaseConfig,
    library_collection_config: CollectionConfig,
    s3_bucket_config: S3BucketConfig,
    library_service_client: Optional[LibraryServiceClient] = None,
    storage_service_client: Optional[StorageServiceClient] = None,
    logger: Optional[Logger] = None,
) -> None:
    """
    Handles the storage of a file by
        - initialising the asset metadata in the library,
        - uploading the asset file to storage, and
        - updating the asset data in the library.

    Args:
        upload_files (UploadFiles): The asset files to be stored.
        summary (Dict[str, List[Any]]): Dictionary to store a summary of actions performed.
        library_database_config (DatabaseConfig): Configuration for the database.
        library_collection_config (CollectionConfig): Configuration for the library collection.
        s3_bucket_config (S3BucketConfig): Configuration for the S3 bucket.
        library_service_client (LibraryServiceClient): Client for interacting with the library service.
        storage_service_client (StorageServiceClient): Client for interacting with the storage service.
        logger (logging.Logger): Logger for logging information.
    """
    logger = logger or getLogger(__name__)
    library_service_client = library_service_client or LibraryServiceClient()
    storage_service_client = storage_service_client or StorageServiceClient()

    logger.info(f"Handling storage file process started ({file_uid=})")

    ################################################################################################

    ### 1. Send to LIBRARY

    ################################################################################################

    usda_upload_file: UploadFile = upload_files.upload_files[0]
    document_upload = DocumentUpload(
        document=Document(
            uid=file_uid,
            document_data=DocumentData(),
            metadata=DocumentMetadata(
                file_stem=usda_upload_file.file_upload.file_details.file_stem,
                mime_type=usda_upload_file.file_upload.file_details.mime_type,
            ),
        )
    )

    document_library_id: str = library_service_client.upload_document(
        database_name=library_database_config.database_name,
        collection_name=library_collection_config.collection_name,
        document_upload=document_upload,
    )

    logger.info(
        f"(1/3) Storage file successfully inserted into library ({file_uid=}, {document_library_id=})"
    )

    ################################################################################################

    ### 2. Send to STORAGE

    ################################################################################################

    num_asset_upload_files: int = len(upload_files.upload_files)

    logger.info(
        f"(2/3) Uploading {num_asset_upload_files} asset upload files to storage ({file_uid=})"
    )

    asset_usda_file_console_url: Optional[str] = None
    start_idx: int = 1

    upload_idx: int
    asset_upload_file: UploadFile
    for upload_idx, asset_upload_file in enumerate(
        upload_files.upload_files, start=start_idx
    ):
        s3_file_upload = S3FileUpload(
            destinaton=S3ObjectLocation(
                bucket_name=s3_bucket_config.bucket_name,
                prefix=str(asset_upload_file.file_upload.file_details.as_path),
                region=s3_bucket_config.region,
            ),
            payload=asset_upload_file.file_upload,
        )

        s3_upload_response: S3UploadResponse = storage_service_client.upload_file(
            file_upload=s3_file_upload
        )

        if upload_idx == start_idx:
            asset_usda_file_console_url = s3_upload_response.console_url

        logger.info(
            f"(3/6) Asset upload file {upload_idx}/{num_asset_upload_files} successfully uploaded to storage ({file_uid=})"
        )

    logger.info(f"(2/3) Storage file successfully uploaded to storage ({file_uid=})")

    ################################################################################################

    ### 3. Update asset data in LIBRARY

    ################################################################################################

    logger.info(f"(3/3) Updating asset data in library (asset files, {file_uid=})")

    document_update_payload = DocumentUpdatePayload(
        filter_criteria={"uid": file_uid},
        update_data={
            MongoUpdateOperator.SET: {
                "document_data.main_url": asset_usda_file_console_url or ""
            }
        },
    )

    library_service_client.update_document(
        database_name=library_database_config.database_name,
        collection_name=library_collection_config.collection_name,
        document_update=DocumentUpdate(
            uid=file_uid,
            payload=document_update_payload,
        ),
    )

    logger.info(
        f"(3/3) Asset data successfully updated in library (asset files, {file_uid=})"
    )

    ####################################################################################################

    ### Update processing summary

    ####################################################################################################

    summary["actions"].append("stored")

    logger.info(f"Handling storage file process successfully completed ({file_uid=})")


def handle_file_rendering(
    uid: str,
    upload_files: UploadFiles,
    summary: Dict[str, List[Any]],
    library_database_config: DatabaseConfig,
    library_collection_config: CollectionConfig,
    s3_bucket_config: S3BucketConfig,
    rendering_details_config: RenderingDetailsConfig,
    weaviate_vector_config: VectorConfig,
    library_service_client: Optional[LibraryServiceClient] = None,
    storage_service_client: Optional[StorageServiceClient] = None,
    rendering_service_client: Optional[RenderingServiceClient] = None,
    vector_service_client: Optional[VectorServiceClient] = None,
    logger: Optional[Logger] = None,
) -> None:
    """
    Handles the rendering of a file by
        - sending the asset file to the rendering service,
        - receiving the rendering result,
        - embedding the asset in the vector database, and
        - updating the asset metadata and data in the library.

    Args:
        upload_files (UploadFiles): The asset files to be rendered.
        summary (Dict[str, List[Any]]): A dictionary to update with the actions performed on the file.
        library_database_config (DatabaseConfig): Configuration for the database.
        library_collection_config (CollectionConfig): Configuration for the library collection.
        s3_bucket_config (S3BucketConfig): Configuration for the S3 bucket.
        library_service_client (LibraryServiceClient): Client for interacting with the library service.
        storage_service_client (StorageServiceClient): Client for interacting with the storage service.
        rendering_service_client (RenderingServiceClient): Client for interacting with the rendering service.
        logger (logging.Logger): Logger for logging information and errors.

    Returns:
        None
    """
    logger = logger or getLogger(__name__)
    library_service_client = library_service_client or LibraryServiceClient()
    storage_service_client = storage_service_client or StorageServiceClient()
    rendering_service_client = rendering_service_client or RenderingServiceClient()
    vector_service_client = vector_service_client or VectorServiceClient()

    logger.info(f"Handling file rendering process started ({uid=})")

    ################################################################################################

    ### 1. Send asset files to RENDERING

    ################################################################################################

    logger.info(f"(1/6) Rendering asset files ({uid=})")

    # NOTE: Reveives rendering images and asset metadata

    render_asset_request = RenderAssetRequest(
        uid=uid,
        rendering_details=RenderingDetails(
            **rendering_details_config.model_dump(mode="json")
        ),
        asset_files=upload_files,
    )

    render_asset_response: RenderAssetResponse = rendering_service_client.render_asset(
        render_asset_request=render_asset_request
    )

    logger.info(f"(1/6) Asset files successfully rendered ({uid=})")

    ################################################################################################

    ### 2. Send to asset metadata to LIBRARY

    ################################################################################################

    logger.info(f"(2/6) Updating asset metadata in library ({uid=})")

    asset_metadata: AssetMetadata = render_asset_response.asset_metadata
    workable_area: ThreeDimensional = (
        asset_metadata.bounding_box.workable_area.rounded()
    )
    document_update_payload = DocumentUpdatePayload(
        filter_criteria={"uid": uid},
        update_data={
            MongoUpdateOperator.SET: {
                "metadata.asset_metadata": asset_metadata.model_dump(mode="json"),
                "metadata.size": workable_area.model_dump(mode="json"),
            }
        },
    )

    library_service_client.update_document(
        database_name=library_database_config.database_name,
        collection_name=library_collection_config.collection_name,
        document_update=DocumentUpdate(
            uid=uid,
            payload=document_update_payload,
        ),
    )

    logger.info(f"(2/6) Asset metadata successfully updated in library ({uid=})")

    ################################################################################################

    ### 3. Upload rendering images to STORAGE

    ################################################################################################

    num_rendering_images: int = len(render_asset_response.image_files.images)

    logger.info(
        f"(3/6) Uploading {num_rendering_images} rendering images to storage ({uid=})"
    )

    usda_upload_file_details: FileDetails = upload_files.upload_files[
        0
    ].file_upload.file_details
    upload_file_renders_prefix_path: Path = (
        Path(usda_upload_file_details.parent)
        / usda_upload_file_details.file_stem
        / "rendering_images"
    )

    asset_rendering_images_console_urls: List[str] = []

    upload_idx: int
    rendering_image_file: ImageFile
    for upload_idx, rendering_image_file in enumerate(
        render_asset_response.image_files.images, start=1
    ):
        s3_file_upload = S3FileUpload(
            destinaton=S3ObjectLocation(
                bucket_name=s3_bucket_config.bucket_name,
                prefix=str(
                    upload_file_renders_prefix_path
                    / rendering_image_file.file_upload.file_details.as_path
                ),  # TODO: Make relative to asset path in s3
                region=s3_bucket_config.region,
            ),
            payload=rendering_image_file.file_upload,
        )

        s3_upload_response: S3UploadResponse = storage_service_client.upload_file(
            file_upload=s3_file_upload
        )

        asset_rendering_images_console_urls.append(s3_upload_response.console_url)

        logger.info(
            f"(3/6) Rendering image {upload_idx}/{num_rendering_images} successfully uploaded to storage ({uid=})"
        )

    logger.info(
        f"(3/6) All {num_rendering_images} rendering images successfully uploaded to storage ({uid=})"
    )

    ################################################################################################

    ### 4. Update asset data in LIBRARY

    ################################################################################################

    logger.info(f"(4/6) Updating asset data in library (rendering files, {uid=})")

    document_update_payload = DocumentUpdatePayload(
        filter_criteria={"uid": uid},
        update_data={
            MongoUpdateOperator.SET: {
                "document_data.preview_urls": asset_rendering_images_console_urls
            }
        },
    )

    library_service_client.update_document(
        database_name=library_database_config.database_name,
        collection_name=library_collection_config.collection_name,
        document_update=DocumentUpdate(
            uid=uid,
            payload=document_update_payload,
        ),
    )

    logger.info(
        f"(4/6) Asset data successfully updated in library (rendering files, {uid=})"
    )

    ################################################################################################

    ### 5. Embed rendering images in vector database

    ################################################################################################

    logger.info(f"(5/6) Embedding rendering images in vector database ({uid=})")

    asset_vector_properties = AssetVectorProperties(
        size=render_asset_response.asset_metadata.bounding_box.workable_area
    )
    embed_images_request = VectorEmbedImagesRequest(
        uid=uid,
        embedding_details=VectorCollectionAndEmbeddingDetails(
            collection_name=weaviate_vector_config.collection_name,
            embedding_provider=weaviate_vector_config.embedding_provider,
            named_vector=weaviate_vector_config.named_vector,
        ),
        image_files=render_asset_response.image_files,
        object_properties=asset_vector_properties.model_dump(mode="json"),
    )

    failed_object_ids: List[str] = vector_service_client.embed_images(
        embed_images_request=embed_images_request
    )

    ################################################################################################

    ### Update processing summary

    ################################################################################################

    summary["actions"].append("rendered")

    if not failed_object_ids:

        logger.info(
            f"(5/6) Successfully embedded rendering images in vector database ({uid=})"
        )

        ############################################################################################

        ### 6. Update asset metadata in LIBRARY

        ############################################################################################

        logger.info(f"(6/6) Updating asset metadata in library (has embedding, {uid=})")

        document_update_payload = DocumentUpdatePayload(
            filter_criteria={"uid": uid},
            update_data={MongoUpdateOperator.SET: {"metadata.has_embedding": True}},
        )

        library_service_client.update_document(
            database_name=library_database_config.database_name,
            collection_name=library_collection_config.collection_name,
            document_update=DocumentUpdate(
                uid=uid,
                payload=document_update_payload,
            ),
        )

        logger.info(
            f"(6/6) Asset metadata successfully updated in library (has embedding, {uid=})"
        )

        ############################################################################################

        ### Update processing summary

        ############################################################################################

        summary["actions"].append("embedded")

        logger.info(f"Handling rendering file process successfully completed ({uid=})")

    logger.error(
        f"(5/6) Failed to embed {len(failed_object_ids)} rendering images in vector database ({uid=}, {failed_object_ids=})"
    )

    logger.info(
        f"(6/6) Skipping updating asset metadata in library (has embedding, {uid=})"
    )

    logger.info(f"Handling rendering file process completed with errors ({uid=})")
