"""The download response carries the artifact's media type (fab/pcb_glb, fab/sch_svg ...), not the S3 object's."""

import urllib.parse
import uuid

import boto3
from botocore.config import Config

from hwplatform.storage import S3ArtifactStore


def test_presigned_get_url_overrides_the_content_type():
    client = boto3.client(
        "s3",
        endpoint_url="http://127.0.0.1:1",
        aws_access_key_id="x",
        aws_secret_access_key="x",
        region_name="us-east-1",
        config=Config(signature_version="s3v4"),
    )
    st = S3ArtifactStore(client, "bucket", uuid.uuid4())
    sha = "a" * 64

    def query(**kw):
        return urllib.parse.parse_qs(urllib.parse.urlparse(st.presigned_get_url(sha, **kw)).query)

    q = query(filename="fab/board_glb", media_type="model/gltf-binary")
    assert q["response-content-type"] == ["model/gltf-binary"]
    assert "attachment" in q["response-content-disposition"][0]
    assert "response-content-type" not in query(filename="x")  # no type given: the object's own stays
