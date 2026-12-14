"""
0단계 정리 작업 회귀 테스트

- 블라인드된 글은 상세 응답에 본문·태그를 싣지 않는다
- 500 에러 응답에 내부 예외 메시지를 싣지 않는다
- debug 기본값은 False
"""

from app.core.config import Settings
from app.services.redis_service import RedisService


def _create(client, auth, content="테스트 게시글"):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert response.status_code == 201
    return response.json()["id"]


def test_blinded_post_detail_hides_content_and_tags(client, auth, new_user):
    post_id = _create(client, auth, "가려져야 할 내용")
    for _ in range(50):
        client.post(f"/api/v1/posts/{post_id}/report", headers=new_user())

    data = client.get(f"/api/v1/posts/{post_id}").json()

    assert data["status"] == "blinded"
    assert data["content"] == ""
    assert data["tags"] == []


def test_active_post_detail_keeps_content(client, auth):
    post_id = _create(client, auth, "보여야 할 내용")
    assert client.get(f"/api/v1/posts/{post_id}").json()["content"] == "보여야 할 내용"


def test_server_error_does_not_leak_exception_text(client, monkeypatch):
    async def boom(self, *args, **kwargs):
        raise RuntimeError("internal-secret-detail")

    monkeypatch.setattr(RedisService, "get_active_posts", boom)

    response = client.get("/api/v1/posts/")

    assert response.status_code == 500
    assert "internal-secret-detail" not in response.text
    assert response.json()["detail"] == "게시글 목록 조회에 실패했습니다."


def test_debug_defaults_to_false(monkeypatch):
    monkeypatch.delenv("DEBUG", raising=False)
    assert Settings(_env_file=None).debug is False
