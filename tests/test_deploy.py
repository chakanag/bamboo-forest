"""
운영 배포 준비 관련 테스트

- OpenAI 키가 없거나 .env.example의 자리표시 값이면 AI 태그 달기를 부르지 않습니다 (비용 없음).
- 키가 없어도 서버가 켜지고 글을 쓸 수 있어야 합니다.
- 가입은 날짜를 따로 넣지 않으면 바로 열립니다.
- 컨테이너 헬스 체크가 쓰는 /health는 Redis 없이도 바로 답합니다.
"""

import re
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings


@pytest.mark.parametrize(
    "key, enabled",
    [
        (None, False),
        ("", False),
        ("   ", False),
        ("your_openai_api_key_here", False),
        ("sk-real-looking-key", True),
    ],
)
def test_ai_tagging_enabled_only_with_real_key(key, enabled):
    settings = Settings(openai_api_key=key)
    assert settings.ai_tagging_enabled is enabled


def test_settings_load_without_openai_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = Settings(_env_file=None)
    assert settings.openai_api_key is None
    assert settings.ai_tagging_enabled is False


def test_post_without_openai_key_skips_tagging(client, auth, fake_openai, monkeypatch):
    monkeypatch.setattr(get_settings(), "openai_api_key", None)
    response = client.post("/api/v1/posts/", json={"content": "키 없는 서버"}, headers=auth)
    assert response.status_code == 201, response.text
    assert fake_openai.calls == []

    star = client.get(f"/api/v1/posts/{response.json()['id']}").json()
    assert star["tags"] == []


def test_post_with_placeholder_key_skips_tagging(client, auth, fake_openai, monkeypatch):
    monkeypatch.setattr(get_settings(), "openai_api_key", "your_openai_api_key_here")
    response = client.post("/api/v1/posts/", json={"content": "자리표시 키"}, headers=auth)
    assert response.status_code == 201, response.text
    assert fake_openai.calls == []


def test_health_for_container_checks(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


@pytest.mark.parametrize("name", ["docker-compose.prod.yml", "deploy/env.production.example"])
def test_signup_is_open_by_default(name):
    """운영 기본값은 가입을 바로 여는 것입니다. 날짜는 운영자가 직접 넣을 때만 씁니다."""
    text = (Path(__file__).parent.parent / name).read_text(encoding="utf-8")
    values = re.findall(r"^[ ]*ACCOUNTS_OPEN_ON[:=][ ]*(.*)$", text, re.M)
    assert values in (["${ACCOUNTS_OPEN_ON:-}"], [""])
