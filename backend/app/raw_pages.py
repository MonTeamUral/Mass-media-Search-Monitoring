"""ТЕСТОВАЯ ВЕРСИЯ: исходные страницы статей из Garage (S3), их сохраняет collector, ключ лежит в news.raw_key.

У backend свой ключ S3 только на чтение (S3_BACKEND_ACCESS_KEY_ID в .env, права выдает infra/garage/init.sh).
Запрос подписывается AWS Signature V4 вручную: нужен один GET, ради него не стоит тащить boto3.
"""

import hashlib
import hmac
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

import httpx

from app.config import settings

TIMEOUT = 15
EMPTY_PAYLOAD_HASH = hashlib.sha256(b"").hexdigest()
SIGNED_HEADERS = "host;x-amz-content-sha256;x-amz-date"


class RawPageMissing(Exception):
    """Страницы нет в хранилище: удалили или collector не смог ее сохранить."""


def configured() -> bool:
    return bool(settings.s3_endpoint and settings.s3_access_key_id)


def _sign(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode(), hashlib.sha256).digest()


def _auth_headers(host: str, path: str) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    day = now.strftime("%Y%m%d")
    scope = f"{day}/{settings.s3_region}/s3/aws4_request"
    canonical_request = "\n".join([
        "GET", path, "",
        f"host:{host}", f"x-amz-content-sha256:{EMPTY_PAYLOAD_HASH}", f"x-amz-date:{amz_date}", "",
        SIGNED_HEADERS, EMPTY_PAYLOAD_HASH,
    ])
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest(),
    ])
    signing_key = _sign(f"AWS4{settings.s3_secret_access_key}".encode(), day)
    for part in (settings.s3_region, "s3", "aws4_request"):
        signing_key = _sign(signing_key, part)
    signature = hmac.new(signing_key, string_to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "x-amz-content-sha256": EMPTY_PAYLOAD_HASH,
        "x-amz-date": amz_date,
        "Authorization": f"AWS4-HMAC-SHA256 Credential={settings.s3_access_key_id}/{scope}, "
                         f"SignedHeaders={SIGNED_HEADERS}, Signature={signature}",
    }


async def fetch(raw_key: str) -> bytes:
    """Сохраненная страница как есть. RawPageMissing, если ее нет; httpx.HTTPError, если Garage не ответил."""
    # Garage понимает только адреса вида http://garage:3900/бакет/ключ
    path = f"/{settings.s3_bucket}/{quote(raw_key, safe='/')}"
    host = urlparse(settings.s3_endpoint).netloc
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(settings.s3_endpoint.rstrip("/") + path, headers=_auth_headers(host, path))
    if response.status_code == 404:
        raise RawPageMissing(raw_key)
    response.raise_for_status()
    return response.content
