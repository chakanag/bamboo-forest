"""
게시글 API 테스트

게시글 생성, 조회, 추천, 신고 기능을 테스트합니다.
Redis, OpenAI, 영구 저장소는 tests/conftest.py에서 가짜로 주입됩니다.
작성·공감·신고에는 익명 토큰(auth, new_user 픽스처)이 필요합니다.
"""


def _create(client, auth, content="테스트 게시글"):
    response = client.post("/api/v1/posts/", json={"content": content}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()["id"]


class TestCreatePost:
    """게시글 생성 테스트"""

    def test_create_post_success(self, client, auth):
        """게시글 생성 성공"""
        response = client.post(
            "/api/v1/posts/", json={"content": "테스트 게시글입니다."}, headers=auth
        )

        assert response.status_code == 201
        data = response.json()
        assert "id" in data
        assert data["content"] == "테스트 게시글입니다."
        assert data["content_type"] == "text"
        assert data["tags"] == []  # 초기에는 빈 태그
        assert data["views"] == 0
        assert data["recommendations"] == 0
        assert data["reports"] == 0
        assert data["score"] == 0
        assert data["brightness"] == 0
        assert data["status"] == "active"
        assert data["ttl_seconds"] == 600  # 기본 10분
        assert data["expires_at"] is not None
        assert "author_id" not in data  # 작성자 익명 ID는 응답에 싣지 않음

    def test_create_post_requires_token(self, client):
        """토큰 없이 작성하면 401"""
        response = client.post("/api/v1/posts/", json={"content": "토큰 없음"})
        assert response.status_code == 401

    def test_create_post_too_long(self, client, auth):
        """너무 긴 게시글 생성 실패"""
        response = client.post("/api/v1/posts/", json={"content": "a" * 201}, headers=auth)

        assert response.status_code == 422  # Validation Error

    def test_create_post_empty(self, client, auth):
        """빈 게시글 생성 실패"""
        response = client.post("/api/v1/posts/", json={"content": ""}, headers=auth)

        assert response.status_code == 422

    def test_create_post_unknown_content_type(self, client, auth):
        """아직 받지 않는 콘텐츠 종류는 422"""
        response = client.post(
            "/api/v1/posts/",
            json={"content": "이미지", "content_type": "image"},
            headers=auth,
        )
        assert response.status_code == 422


class TestGetPosts:
    """게시글 목록 조회 테스트"""

    def test_get_posts_empty(self, client):
        """빈 게시글 목록 조회"""
        response = client.get("/api/v1/posts/")

        assert response.status_code == 200
        data = response.json()
        assert data["posts"] == []
        assert data["total"] == 0
        assert data["page"] == 1
        assert data["per_page"] == 20

    def test_get_posts_with_data(self, client, auth):
        """게시글 목록 조회 (데이터 있음, 최신순)"""
        first = _create(client, auth, "게시글 1")
        second = _create(client, auth, "게시글 2")

        response = client.get("/api/v1/posts/")

        assert response.status_code == 200
        data = response.json()
        assert [p["id"] for p in data["posts"]] == [second, first]
        assert data["total"] == 2

    def test_get_posts_rejects_bad_page(self, client):
        assert client.get("/api/v1/posts/?page=0").status_code == 422


class TestGetPost:
    """게시글 상세 조회 테스트"""

    def test_get_post_success(self, client, auth):
        """토큰이 있으면 상세 조회 시 조회수 1 증가"""
        post_id = _create(client, auth)

        response = client.get(f"/api/v1/posts/{post_id}", headers=auth)

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == post_id
        assert data["content"] == "테스트 게시글"
        assert data["views"] == 1

    def test_get_post_without_token_does_not_count(self, client, auth):
        """토큰 없이 보면 조회수가 오르지 않음"""
        post_id = _create(client, auth)

        data = client.get(f"/api/v1/posts/{post_id}").json()

        assert data["views"] == 0

    def test_get_post_not_found(self, client):
        """존재하지 않는 게시글 조회 실패"""
        response = client.get("/api/v1/posts/nonexistent_post")

        assert response.status_code == 404
        assert "detail" in response.json()


class TestRecommendPost:
    """게시글 추천 테스트"""

    def test_recommend_post_success(self, client, auth):
        """추천 성공: 점수와 수명이 함께 오름"""
        post_id = _create(client, auth)

        response = client.post(f"/api/v1/posts/{post_id}/recommend", headers=auth)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["recommendations"] == 1
        assert data["score"] == 5
        assert data["brightness"] == 0.05
        assert data["ttl_seconds"] >= 600 + 5 * 60 - 2  # 5점 × 60초 연장

    def test_recommend_requires_token(self, client, auth):
        post_id = _create(client, auth)
        assert client.post(f"/api/v1/posts/{post_id}/recommend").status_code == 401

    def test_recommend_post_not_found(self, client, auth):
        """존재하지 않는 게시글 추천 실패"""
        response = client.post("/api/v1/posts/nonexistent_post/recommend", headers=auth)

        assert response.status_code == 404


class TestReportPost:
    """게시글 신고 테스트"""

    def test_report_post_success(self, client, auth):
        """게시글 신고 성공"""
        post_id = _create(client, auth)

        response = client.post(f"/api/v1/posts/{post_id}/report", headers=auth)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["reports"] == 1

    def test_report_post_blind(self, client, auth, new_user):
        """서로 다른 50명이 신고하면 블라인드"""
        post_id = _create(client, auth)

        for _ in range(50):
            response = client.post(f"/api/v1/posts/{post_id}/report", headers=new_user())

        assert response.status_code == 200
        data = response.json()
        assert data["reports"] == 50
        assert "블라인드되었습니다" in data["message"]

    def test_report_post_not_found(self, client, auth):
        """존재하지 않는 게시글 신고 실패"""
        response = client.post("/api/v1/posts/nonexistent_post/report", headers=auth)

        assert response.status_code == 404


class TestRanking:
    """랭킹 조회 테스트"""

    def test_get_views_ranking(self, client, auth, new_user):
        """조회수 랭킹 조회 (1인 1회)"""
        post1 = _create(client, auth, "게시글 1")
        _create(client, auth, "게시글 2")

        client.get(f"/api/v1/posts/{post1}", headers=new_user())
        client.get(f"/api/v1/posts/{post1}", headers=new_user())  # post1: 2명

        response = client.get("/api/v1/posts/ranking/views")

        assert response.status_code == 200
        data = response.json()
        assert data[0]["id"] == post1
        assert data[0]["views"] == 2

    def test_get_recs_ranking(self, client, auth, new_user):
        """추천수 랭킹 조회"""
        post1 = _create(client, auth, "게시글 1")
        _create(client, auth, "게시글 2")

        for _ in range(10):
            client.post(f"/api/v1/posts/{post1}/recommend", headers=new_user())

        response = client.get("/api/v1/posts/ranking/recs")

        assert response.status_code == 200
        data = response.json()
        assert data[0]["id"] == post1
        assert data[0]["recommendations"] == 10


class TestHealthAndRoot:
    """헬스 체크 및 루트 엔드포인트 테스트"""

    def test_health_check(self, client):
        """헬스 체크"""
        response = client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "app_name" in data
        assert "version" in data

    def test_root_endpoint(self, client):
        """루트 엔드포인트"""
        response = client.get("/")

        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["docs"] == "/docs"
        assert data["health"] == "/health"
