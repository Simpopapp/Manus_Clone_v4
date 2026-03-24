"""
File Manager Service
Manages file operations including S3 uploads
"""

import os
import asyncio
import logging
import hashlib
try:
    import boto3
except ImportError:
    boto3 = None
from typing import List, Dict, Any, Optional
from pathlib import Path
try:
    from botocore.exceptions import ClientError
except ImportError:
    ClientError = Exception

logger = logging.getLogger(__name__)


class FileManager:
    def __init__(self):
        self.s3_client = None
        self._initialized = False

    def _get_s3_client(self):
        if not self.s3_client:
            try:
                self.s3_client = boto3.client("s3")
            except Exception as e:
                logger.error(f"Failed to create S3 client: {e}")
                return None
        return self.s3_client

    async def check_file_exists(self, path: str) -> bool:
        return Path(path).exists()

    async def check_files_exist(self, paths: List[str]) -> Dict[str, bool]:
        result = {}
        for path in paths:
            result[path] = Path(path).exists()
        return result

    async def check_files_exist_abs(self, paths: List[str]) -> Dict[str, bool]:
        return await self.check_files_exist(paths)

    async def batch_read(
        self, file_specs: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        results = []

        for spec in file_specs:
            path = spec.get("path")
            max_size = spec.get("max_size", 1024 * 1024)

            try:
                file_path = Path(path)
                if not file_path.exists():
                    results.append({"path": path, "exists": False})
                    continue

                if file_path.stat().st_size > max_size:
                    results.append(
                        {
                            "path": path,
                            "exists": True,
                            "size": file_path.stat().st_size,
                            "truncated": True,
                            "content": None,
                        }
                    )
                    continue

                content = await asyncio.to_thread(open(file_path, "rb").read)

                results.append(
                    {
                        "path": path,
                        "exists": True,
                        "size": len(content),
                        "content": content.decode("utf-8", errors="replace")
                        if isinstance(content, bytes)
                        else content,
                        "truncated": False,
                    }
                )

            except Exception as e:
                results.append({"path": path, "exists": False, "error": str(e)})

        return results

    async def upload_to_s3(
        self, file_path: str, bucket: str = "vida-private", key: Optional[str] = None
    ) -> Dict[str, Any]:
        client = self._get_s3_client()
        if not client:
            return {"success": False, "error": "S3 client not available"}

        try:
            file_key = key or f"uploads/{Path(file_path).name}"

            client.upload_file(file_path, bucket, file_key)

            presigned_url = client.generate_presigned_url(
                "get_object", Params={"Bucket": bucket, "Key": file_key}, ExpiresIn=3600
            )

            return {
                "success": True,
                "bucket": bucket,
                "key": file_key,
                "url": presigned_url,
            }

        except ClientError as e:
            logger.error(f"S3 upload error: {e}")
            return {"success": False, "error": str(e)}

    async def upload_files_to_s3(
        self, files: List[Dict[str, str]], bucket: str = "vida-private"
    ) -> List[Dict[str, Any]]:
        results = []

        for file_spec in files:
            file_path = file_spec.get("path")
            key = file_spec.get("key")
            result = await self.upload_to_s3(file_path, bucket, key)
            results.append(result)

        return results

    async def multipart_upload_to_s3(
        self,
        file_path: str,
        bucket: str = "vida-private",
        key: Optional[str] = None,
        part_size: int = 5 * 1024 * 1024,
    ) -> Dict[str, Any]:
        client = self._get_s3_client()
        if not client:
            return {"success": False, "error": "S3 client not available"}

        try:
            file_key = key or f"uploads/{Path(file_path).name}"
            file_size = Path(file_path).stat().st_size

            response = client.create_multipart_upload(Bucket=bucket, Key=file_key)
            upload_id = response["UploadId"]

            parts = []
            part_number = 1

            with open(file_path, "rb") as f:
                while True:
                    chunk = f.read(part_size)
                    if not chunk:
                        break

                    part = client.upload_part(
                        Body=chunk,
                        Bucket=bucket,
                        Key=file_key,
                        UploadId=upload_id,
                        PartNumber=part_number,
                    )
                    parts.append({"PartNumber": part_number, "ETag": part["ETag"]})
                    part_number += 1

            client.complete_multipart_upload(
                Bucket=bucket,
                Key=file_key,
                UploadId=upload_id,
                MultipartUpload={"Parts": parts},
            )

            return {
                "success": True,
                "bucket": bucket,
                "key": file_key,
                "size": file_size,
            }

        except ClientError as e:
            logger.error(f"S3 multipart upload error: {e}")
            return {"success": False, "error": str(e)}

    async def store_parallel_tasks_result(
        self, task_id: str, results: Dict[str, Any]
    ) -> Dict[str, Any]:
        storage_path = Path("/tmp/manus-tasks") / task_id
        storage_path.mkdir(parents=True, exist_ok=True)

        import json

        result_file = storage_path / "result.json"

        async with aiofiles.open(result_file, "w") as f:
            await f.write(json.dumps(results, indent=2))

        return {"success": True, "path": str(result_file), "task_id": task_id}

    async def compute_file_hash(
        self, file_path: str, algorithm: str = "sha256"
    ) -> Optional[str]:
        try:
            hash_obj = hashlib.new(algorithm)
            async with aiofiles.open(file_path, "rb") as f:
                while True:
                    chunk = await f.read(8192)
                    if not chunk:
                        break
                    hash_obj.update(chunk)
            return hash_obj.hexdigest()
        except Exception as e:
            logger.error(f"Hash computation error: {e}")
            return None

    async def list_directory(
        self, directory: str, recursive: bool = False
    ) -> List[Dict[str, Any]]:
        results = []

        try:
            path = Path(directory)
            if not path.exists() or not path.is_dir():
                return []

            if recursive:
                for item in path.rglob("*"):
                    results.append(
                        {
                            "path": str(item),
                            "is_dir": item.is_dir(),
                            "size": item.stat().st_size if item.is_file() else 0,
                            "name": item.name,
                        }
                    )
            else:
                for item in path.iterdir():
                    results.append(
                        {
                            "path": str(item),
                            "is_dir": item.is_dir(),
                            "size": item.stat().st_size if item.is_file() else 0,
                            "name": item.name,
                        }
                    )

        except Exception as e:
            logger.error(f"Directory listing error: {e}")

        return results
