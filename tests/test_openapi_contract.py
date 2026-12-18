"""
OpenAPI 계약 테스트

contracts/openapi.json은 웹·iOS·Android가 함께 쓰는 API 계약입니다.
API를 바꾸면 이 테스트가 실패하니, 의도한 변경이면 계약을 갱신하세요:

    python scripts/openapi_contract.py --write
"""

import copy
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "openapi_contract", ROOT / "scripts" / "openapi_contract.py"
)
contract = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contract)


@pytest.fixture(scope="module")
def schema():
    return contract.current_schema()


def test_api_matches_committed_contract(schema):
    committed = contract.load_contract()
    if contract.dump(committed) != contract.dump(schema):
        problems = contract.breaking_changes(committed, schema)
        detail = "\n".join(f"- {p}" for p in problems) or "- (호환성은 유지되는 변경)"
        pytest.fail(
            "API가 contracts/openapi.json과 다릅니다.\n"
            f"{detail}\n"
            "의도한 변경이면 `python scripts/openapi_contract.py --write`로 갱신하세요."
        )


def test_check_command_passes():
    assert contract.main([]) == 0


def test_contract_covers_clients_needs(schema):
    """클라이언트가 기대는 핵심 경로와 서버 계산 값이 계약에 있는지"""
    paths = schema["paths"]
    for path in (
        "/api/v1/auth/anonymous",
        "/api/v1/posts/",
        "/api/v1/posts/{post_id}",
        "/api/v1/posts/{post_id}/recommend",
        "/api/v1/posts/{post_id}/report",
        "/api/v1/posts/permanent",
        "/api/v1/stream",
    ):
        assert path in paths, path
    assert "text/event-stream" in paths["/api/v1/stream"]["get"]["responses"]["200"]["content"]

    post = schema["components"]["schemas"]["PostResponse"]["properties"]
    for field in ("ttl_seconds", "expires_at", "brightness", "score", "status"):
        assert field in post
    created = schema["components"]["schemas"]["PostCreateResponse"]["properties"]
    assert "support" in created
    rejected = schema["paths"]["/api/v1/posts/"]["post"]["responses"]["400"]
    assert rejected["content"]["application/json"]["schema"]["$ref"].endswith(
        "ContentRejectedResponse"
    )


class TestBreakingChanges:
    def test_identical_has_none(self, schema):
        assert contract.breaking_changes(schema, copy.deepcopy(schema)) == []

    def test_adding_optional_field_is_fine(self, schema):
        new = copy.deepcopy(schema)
        new["components"]["schemas"]["PostResponse"]["properties"]["mood"] = {"type": "string"}
        assert contract.breaking_changes(schema, new) == []

    def test_removed_endpoint(self, schema):
        new = copy.deepcopy(schema)
        del new["paths"]["/api/v1/posts/{post_id}/report"]
        assert "엔드포인트 삭제: POST /api/v1/posts/{post_id}/report" in contract.breaking_changes(
            schema, new
        )

    def test_removed_field(self, schema):
        new = copy.deepcopy(schema)
        del new["components"]["schemas"]["PostResponse"]["properties"]["brightness"]
        assert "필드 삭제: PostResponse.brightness" in contract.breaking_changes(schema, new)

    def test_changed_type(self, schema):
        new = copy.deepcopy(schema)
        new["components"]["schemas"]["PostResponse"]["properties"]["score"] = {"type": "string"}
        assert "필드 타입 변경: PostResponse.score" in contract.breaking_changes(schema, new)

    def test_removed_enum_value(self, schema):
        new = copy.deepcopy(schema)
        enum = new["components"]["schemas"]["PostStatus"]["enum"]
        enum.remove("blinded")
        assert "허용 값 삭제: PostStatus = blinded" in contract.breaking_changes(schema, new)

    def test_new_required_request_field(self, schema):
        new = copy.deepcopy(schema)
        create = new["components"]["schemas"]["PostCreate"]
        create["properties"]["captcha"] = {"type": "string"}
        create["required"] = [*create.get("required", []), "captcha"]
        assert "요청에 새 필수 필드: PostCreate.captcha" in contract.breaking_changes(schema, new)

    def test_new_required_parameter(self, schema):
        new = copy.deepcopy(schema)
        op = new["paths"]["/api/v1/posts/"]["get"]
        op.setdefault("parameters", []).append(
            {"in": "query", "name": "region", "required": True, "schema": {"type": "string"}}
        )
        assert "새 필수 파라미터: GET /api/v1/posts/ region" in contract.breaking_changes(
            schema, new
        )
