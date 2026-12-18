"""
AI 서비스

OpenAI API를 사용하여 게시글의 카테고리 태깅 및 감정 분석을 수행합니다.
"""

import ast
import json
from typing import Optional

import redis.asyncio as redis
from openai import AsyncOpenAI

from app.core.config import get_settings
from app.services import events
from app.services.redis_service import RedisService
from loguru import logger

settings = get_settings()

MAX_TAG_LENGTH = 5
MAX_TAGS = 3
DEFAULT_TAGS = ["기타"]


def parse_tags(text: Optional[str]) -> list[str]:
    """
    모델 응답에서 태그 리스트를 추출합니다.

    JSON 리스트(["일상", "감성"])를 우선 읽고, 파이썬 리스트 표기(['일상'])도 허용합니다.
    코드 블록(```)으로 감싸진 응답도 처리합니다. 읽을 수 없으면 기본 태그를 반환합니다.
    """
    if not text:
        return list(DEFAULT_TAGS)

    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()

    parsed = None
    for loader in (json.loads, ast.literal_eval):
        try:
            parsed = loader(cleaned)
            break
        except (ValueError, SyntaxError, TypeError):
            continue

    if not isinstance(parsed, list):
        return list(DEFAULT_TAGS)

    tags: list[str] = []
    for tag in parsed:
        tag = str(tag).strip().lstrip("#")[:MAX_TAG_LENGTH]
        if tag and tag not in tags:
            tags.append(tag)
    return tags[:MAX_TAGS] or list(DEFAULT_TAGS)


class AIService:
    """
    AI 태깅 및 분석 서비스
    """

    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def tag_post(self, post_id: str, content: str) -> list[str]:
        """
        게시글 태깅 (비동기 처리)

        OpenAI를 사용하여 게시글 내용에서 카테고리 태그를 생성합니다.
        백그라운드에서 비동기로 실행되어 API 응답을 막지 않습니다.

        Args:
            post_id: 게시글 ID
            content: 게시글 내용

        Returns:
            list[str]: 생성된 태그 목록
        """
        try:
            logger.info(f"AI 태깅 시작: {post_id}")

            # OpenAI API 호출
            response = await self.client.chat.completions.create(
                model=settings.openai_model,
                messages=[
                    {
                        "role": "system",
                        "content": "당신은 익명 커뮤니티 게시글을 분석하여 태그를 생성하는 AI입니다. "
                        "게시글 내용을 읽고, 2-3개의 짧은 태그(한국어, 최대 5자)를 생성하세요. "
                        "태그만 JSON 배열로 반환하세요. "
                        '예: ["일상", "감성"] 또는 ["질문", "개발"]',
                    },
                    {"role": "user", "content": content},
                ],
                temperature=0.7,
                max_tokens=100,
            )

            # 응답 파싱
            tags = parse_tags(response.choices[0].message.content)

            logger.info(f"AI 태깅 완료: {post_id}, 태그: {tags}")

            # Redis에 태그 저장 (API가 읽는 'tags' 필드에 JSON으로, 만료된 글이면 저장 안 함)
            saved = await RedisService(self.redis).update_tags(post_id, tags)
            if saved:
                await events.publish(self.redis, events.STAR_UPDATED, {"id": post_id, "tags": tags})
            else:
                logger.info(f"AI 태깅 결과 버림 (게시글 만료): {post_id}")

            return tags

        except Exception as e:
            logger.error(f"AI 태깅 실패: {post_id}, 에러: {str(e)}")
            # 실패 시 기본 태그 반환
            return ["기타"]

    async def analyze_sentiment(self, content: str) -> dict:
        """
        감정 분석 (옵션)

        게시글의 긍정/부정 감정을 분석합니다.

        Args:
            content: 게시글 내용

        Returns:
            dict: 감정 분석 결과
        """
        try:
            response = await self.client.chat.completions.create(
                model=settings.openai_model,
                messages=[
                    {
                        "role": "system",
                        "content": "당신은 텍스트의 감정을 분석하는 AI입니다. "
                        "텍스트를 읽고, 'positive', 'neutral', 'negative' 중 하나로 분류하세요. "
                        "반환 형식: {'sentiment': 'positive', 'confidence': 0.85}",
                    },
                    {"role": "user", "content": content},
                ],
                temperature=0.3,
                max_tokens=50,
            )

            content_text = response.choices[0].message.content
            sentiment_data = ast.literal_eval(content_text)

            return sentiment_data

        except Exception as e:
            logger.error(f"감정 분석 실패: {str(e)}")
            return {"sentiment": "neutral", "confidence": 0.0}
