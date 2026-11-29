"""The download response carries the artifact's validated media type and safe disposition headers."""

import asyncio
import urllib.parse
import uuid
from types import SimpleNamespace

import boto3
from botocore.config import Config
from hwflow.artifacts import DEFAULT_MEDIA_TYPE, LocalCAS

from hwplatform.api.downloads import serve_object
from hwplatform.storage import S3ArtifactStore, safe_media_type
from hwplatform.tenancy import TenantContext


def _store() -> S3ArtifactStore:
    client = boto3.client(
        "s3",
        endpoint_url="http://127.0.0.1:1",
        aws_access_key_id="x",
        aws_secret_access_key="x",
        region_name="us-east-1",
        config=Config(signature_version="s3v4"),
    )
    return S3ArtifactStore(client, "bucket", uuid.uuid4())


def test_presigned_get_url_overrides_the_content_type():
    st = _store()
    sha = "a" * 64

    def query(**kw):
        return urllib.parse.parse_qs(urllib.parse.urlparse(st.presigned_get_url(sha, **kw)).query)

    q = query(filename="fab/board_glb", media_type="model/gltf-binary")
    assert q["response-content-type"] == ["model/gltf-binary"]
    assert "attachment" in q["response-content-disposition"][0]
    assert "response-content-type" not in query(filename="x")  # no type given: the object's own stays


def test_presigned_get_url_sanitizes_media_type_and_forces_attachment_without_filename():
    st = _store()
    sha = "b" * 64

    def query(**kw):
        return urllib.parse.parse_qs(urllib.parse.urlparse(st.presigned_get_url(sha, **kw)).query)

    # SVG without a filename must still force Content-Disposition: attachment (no inline SVG on S3 origin)
    q_svg = query(media_type="image/svg+xml")
    assert q_svg["response-content-type"] == ["image/svg+xml"]
    assert q_svg["response-content-disposition"] == ["attachment"]

    # Active HTML/JS and malformed / CRLF-injected values are downgraded to application/octet-stream
    for bad in (
        "text/html",
        "application/xhtml+xml",
        "text/javascript",
        "application/javascript",
        "image/png\r\nX-Evil: 1",
        "text/plain; charset=utf-8",
        "not-a-mime-type",
    ):
        assert safe_media_type(bad) == DEFAULT_MEDIA_TYPE
        q_bad = query(filename="x", media_type=bad)
        assert q_bad["response-content-type"] == [DEFAULT_MEDIA_TYPE]


def test_serve_object_streaming_sets_nosniff_and_forces_attachment_for_svg(tmp_path, monkeypatch):
    from hwplatform.api import downloads

    cas = LocalCAS(tmp_path / "cas")
    ref = cas.put_bytes(b"<svg/>", media_type="image/svg+xml")
    monkeypatch.setattr(downloads, "download_store", lambda _req, _ctx: None)
    monkeypatch.setattr(downloads, "tenant_store", lambda _req, _ctx: cas)
    req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(s3_download_url_ttl_s=300)))
    )
    ctx = TenantContext(tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), role="owner")

    resp = asyncio.run(
        serve_object(req, ctx, ref.sha256, filename="fab/sch.svg", media_type="image/svg+xml", inline=True)
    )
    assert resp.media_type == "image/svg+xml"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-disposition"].startswith("attachment;")

    # Active HTML is downgraded to octet-stream and forced to attachment
    resp_html = asyncio.run(
        serve_object(req, ctx, ref.sha256, filename="evil.html", media_type="text/html", inline=True)
    )
    assert resp_html.media_type == DEFAULT_MEDIA_TYPE
    assert resp_html.headers["x-content-type-options"] == "nosniff"
    assert resp_html.headers["content-disposition"].startswith("attachment;")

    # Benign non-active types still allow inline when requested
    resp_png = asyncio.run(
        serve_object(req, ctx, ref.sha256, filename="top.png", media_type="image/png", inline=True)
    )
    assert resp_png.media_type == "image/png"
    assert resp_png.headers["x-content-type-options"] == "nosniff"
    assert resp_png.headers["content-disposition"].startswith("inline;")
