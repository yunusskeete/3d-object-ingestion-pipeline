import json
import os
import uuid
from pathlib import Path
from typing import List

import requests
from dotenv import load_dotenv
from python_utils.configs.rendering_config import get_rendering_details_config
from python_utils.model_schemas.common import Base64StringContent
from python_utils.model_schemas.files import (
    FileDetails,
    FileUpload,
    UploadFile,
    UploadFiles,
)
from python_utils.model_schemas.rendering import RenderAssetRequest, RenderingDetails
from python_utils.utils.file_utils import encode_file_to_base64
from requests import Response

from liveliness import assert_liveliness

prefix: str = "INGESTION"
PROTOCOL: str = os.environ[f"{prefix}_PROTOCOL"]
HOST: str = os.environ[f"{prefix}_HOST"]
PORT: int = int(os.environ[f"{prefix}_PORT"])
TIMEOUT: int = int(os.environ[f"{prefix}_TIMEOUT"])

rendering_details = RenderingDetails(
    **get_rendering_details_config().model_dump(mode="json")
)


if __name__ == "__main__":
    assert load_dotenv(dotenv_path=Path(".env"))

    assert_liveliness()

    path_to_assets: str = (
        "~/Documents/SpatialIntelligence/Assets/NvidiaOmniverseAssetPacks/Residential/Residential_NVD@10012/Assets/ArchVis/Residential"
    )
    assets_path: Path = Path(path_to_assets).expanduser()
    assert assets_path.exists()

    furniture_path: Path = assets_path / "Furniture"
    assert furniture_path.exists()

    furniture_categories_paths: List[Path] = list(sorted(furniture_path.glob("*")))
    num_furniture_categories: int = len(furniture_categories_paths)
    assert num_furniture_categories > 0

    failed_asset_paths: List[Path] = [
        # Furniture/Bookshelves/TetriminoShelf_Var01.usd
    ]

    furniture_category_path: Path
    for furniture_category_idx, furniture_category_path in enumerate(
        furniture_categories_paths, start=1
    ):
        assert furniture_category_path.is_dir()
        print(
            f"\n(cat {furniture_category_idx}/{num_furniture_categories}) {furniture_category_path.relative_to(assets_path)}"
        )

        category_assets_paths: List[Path] = list(
            sorted(
                asset_path
                for asset_path in furniture_category_path.glob("*")
                if asset_path.is_file()
            )
        )
        num_category_assets: int = len(category_assets_paths)

        if num_category_assets > 0:
            category_textures_path: Path = furniture_category_path / "Textures"
            assert category_textures_path.exists() and category_textures_path.is_dir()

            asset_usd_file_path: Path
            for asset_idx, asset_usd_file_path in enumerate(
                category_assets_paths, start=1
            ):
                print(
                    f" - (asset {asset_idx}/{num_category_assets}) {asset_usd_file_path.relative_to(assets_path)}"
                )

                asset_file_paths: List[Path] = [
                    asset_usd_file_path,
                    *list(
                        sorted(
                            asset_texture_path
                            for asset_texture_path in category_textures_path.glob("*")
                            if asset_texture_path.is_file()
                        )
                    ),
                ]
                assert len(asset_file_paths) > 1

                asset_uid: str = str(uuid.uuid4())
                print(f"    - {asset_uid=} ({len(asset_file_paths)} files)")

                asset_rendering_request: RenderAssetRequest = RenderAssetRequest(
                    uid=asset_uid,
                    rendering_details=RenderingDetails(
                        **get_rendering_details_config().model_dump(mode="json")
                    ),
                    asset_files=UploadFiles(
                        upload_files=[
                            UploadFile(
                                url="",
                                file_upload=FileUpload(
                                    file_details=FileDetails(
                                        file_stem=file_path.stem,
                                        mime_type=file_path.suffix,
                                        parent=(
                                            str(
                                                file_path.relative_to(
                                                    furniture_path
                                                ).parent
                                            )
                                            if (
                                                file_path.relative_to(
                                                    furniture_path
                                                ).parent
                                                != Path(".")
                                            )
                                            else None
                                        ),
                                    ),
                                    file_content=Base64StringContent(
                                        base64_string_content=encode_file_to_base64(
                                            file_path=file_path
                                        )
                                    ),
                                ),
                            )
                            for file_path in asset_file_paths
                        ]
                    ),
                )

                processing_summary_response: Response = requests.post(
                    f"{PROTOCOL}://{HOST}:{PORT}/asset/upload",
                    json=asset_rendering_request.asset_files.model_dump(mode="json"),
                    timeout=TIMEOUT * 10,
                )

                try:
                    processing_summary_response.raise_for_status()

                except requests.exceptions.HTTPError as err:
                    print(err)

                    failed_asset_paths.append(asset_usd_file_path)

                    continue

    print(failed_asset_paths)

    # JSON dump
    with open("failed_assets.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "failed_asset_paths": [
                    str(failed_asset_path).replace(str(Path.home()), "~")
                    for failed_asset_path in failed_asset_paths
                ]
            },
            f,
            indent=4,
        )
