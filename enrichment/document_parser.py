"""
Document Parser.

Extracts text content from uploaded documents (PDFs, images).
"""

import os
from datetime import datetime
from typing import Optional, List, Dict, Any
import logging

from .models import TaskStatus

logger = logging.getLogger(__name__)

# Try to import PDF library
try:
    import fitz  # PyMuPDF
    PYMUPDF_AVAILABLE = True
except ImportError:
    PYMUPDF_AVAILABLE = False
    logger.warning("PyMuPDF not installed. PDF parsing will be limited.")

# Try to import PIL for images
try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
    logger.warning("Pillow not installed. Image parsing will be limited.")


class DocumentParser:
    """
    Parses uploaded documents and extracts text content.
    Supports PDFs and images.
    """

    def __init__(self):
        self.supported_types = {
            "application/pdf": self._parse_pdf,
            "image/png": self._parse_image,
            "image/jpeg": self._parse_image,
            "image/jpg": self._parse_image,
        }

    async def parse_all(self, documents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Parse multiple documents.

        Args:
            documents: List of document metadata with 'url' and 'content_type'

        Returns:
            List of parsed results with content
        """
        results = []
        
        for doc in documents:
            try:
                result = await self.parse(
                    file_path=doc.get("url") or doc.get("file_path"),
                    content_type=doc.get("content_type", "application/pdf"),
                    filename=doc.get("filename", "document")
                )
                results.append(result)
            except Exception as e:
                logger.error(f"Failed to parse document {doc.get('filename')}: {e}")
                results.append({
                    "filename": doc.get("filename"),
                    "status": TaskStatus.FAILED.value,
                    "error": str(e),
                    "content": None
                })
        
        return results

    async def parse(
        self,
        file_path: str,
        content_type: str,
        filename: str
    ) -> Dict[str, Any]:
        """
        Parse a single document.

        Args:
            file_path: Path to the file (local or S3 URL)
            content_type: MIME type of the file
            filename: Original filename

        Returns:
            Dictionary with parsed content
        """
        result = {
            "filename": filename,
            "content_type": content_type,
            "status": TaskStatus.IN_PROGRESS.value,
            "parsed_at": datetime.utcnow().isoformat(),
            "content": None,
            "pages": 0,
            "error": None
        }

        try:
            # Get the parser for this content type
            parser = self.supported_types.get(content_type)
            
            if not parser:
                result["status"] = TaskStatus.SKIPPED.value
                result["error"] = f"Unsupported content type: {content_type}"
                return result

            # Handle S3 URLs - download first
            if file_path.startswith("s3://"):
                file_path = await self._download_from_s3(file_path)

            # Parse the document
            content, pages = await parser(file_path)
            
            result["content"] = content
            result["pages"] = pages
            result["status"] = TaskStatus.COMPLETED.value
            
            logger.info(f"Successfully parsed {filename}: {pages} pages")

        except Exception as e:
            logger.error(f"Document parse failed for {filename}: {e}")
            result["status"] = TaskStatus.FAILED.value
            result["error"] = str(e)

        return result

    async def _parse_pdf(self, file_path: str) -> tuple[str, int]:
        """Parse PDF document using PyMuPDF."""
        if not PYMUPDF_AVAILABLE:
            raise ImportError("PyMuPDF is not installed. Run: pip install pymupdf")

        content_parts = []
        page_count = 0

        try:
            doc = fitz.open(file_path)
            page_count = len(doc)

            for page_num, page in enumerate(doc):
                text = page.get_text()
                if text.strip():
                    content_parts.append(f"--- Page {page_num + 1} ---\n{text}")

            doc.close()

        except Exception as e:
            raise Exception(f"Failed to parse PDF: {e}")

        content = "\n\n".join(content_parts)
        
        # Limit content length
        if len(content) > 20000:
            content = content[:20000] + "\n... [content truncated]"

        return content, page_count

    async def _parse_image(self, file_path: str) -> tuple[str, int]:
        """
        Parse image file.
        
        Note: For actual text extraction from images, you'd need OCR (Tesseract).
        This is a placeholder that returns image metadata.
        """
        if not PIL_AVAILABLE:
            raise ImportError("Pillow is not installed. Run: pip install pillow")

        try:
            with Image.open(file_path) as img:
                width, height = img.size
                format_type = img.format
                
                # Return metadata as content (OCR would go here)
                content = f"Image: {format_type}, Size: {width}x{height}"
                
                # Note: For actual OCR, you'd use pytesseract:
                # import pytesseract
                # content = pytesseract.image_to_string(img)
                
                return content, 1

        except Exception as e:
            raise Exception(f"Failed to parse image: {e}")

    async def _download_from_s3(self, s3_url: str) -> str:
        """Download file from S3 to temp location."""
        import tempfile
        import boto3
        
        # Parse S3 URL: s3://bucket/key
        parts = s3_url.replace("s3://", "").split("/", 1)
        bucket = parts[0]
        key = parts[1] if len(parts) > 1 else ""
        
        # Create temp file
        suffix = os.path.splitext(key)[1] or ".tmp"
        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        temp_path = temp_file.name
        temp_file.close()
        
        # Download from S3
        s3 = boto3.client("s3")
        s3.download_file(bucket, key, temp_path)
        
        return temp_path


# Convenience function
async def parse_documents(documents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Parse multiple documents and return results."""
    parser = DocumentParser()
    return await parser.parse_all(documents)
