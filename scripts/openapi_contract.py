"""
OpenAPI 계약 검사

FastAPI가 만드는 OpenAPI 스키마를 웹·iOS·Android가 함께 쓰는 계약으로 삼습니다.
계약 파일(contracts/openapi.json)을 저장소에 두고, API가 바뀌면 이 파일도 같이
바뀌어야 테스트가 통과합니다. 그래서 PR 차이에 API 변경이 그대로 보입니다.

사용법 (저장소 루트에서):
    python scripts/openapi_contract.py           # 계약과 지금 API 비교 (다르면 종료 코드 1)
    python scripts/openapi_contract.py --write   # 지금 API로 계약 파일 갱신

갱신할 때 기존 클라이언트를 깨뜨리는 변경(경로·필드 삭제, 타입 변경, 요청에 새 필수
필드 등)이 있으면 목록으로 알려 줍니다. 그런 변경은 /api/v2처럼 새 버전으로 내는 것을
먼저 검토하세요.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONTRACT_PATH = ROOT / "contracts" / "openapi.json"
HTTP_METHODS = ("get", "put", "post", "delete", "patch", "options", "head")

Schema = dict[str, Any]


def current_schema() -> Schema:
    """지금 코드의 OpenAPI 스키마 (환경마다 달라지는 info는 뺍니다)"""
    # 스키마만 만들 때는 실제 키가 필요 없습니다.
    os.environ.setdefault("OPENAI_API_KEY", "contract-check")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app.main import app

    schema = app.openapi()
    return {
        "openapi": schema["openapi"],
        "paths": schema.get("paths", {}),
        "components": schema.get("components", {}),
    }


def dump(schema: Schema) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def load_contract(path: Path = CONTRACT_PATH) -> Schema:
    return json.loads(path.read_text(encoding="utf-8"))


def _operations(schema: Schema) -> dict[tuple[str, str], Schema]:
    ops = {}
    for path, item in schema.get("paths", {}).items():
        for method in HTTP_METHODS:
            if method in item:
                ops[(method.upper(), path)] = item[method]
    return ops


def _request_schema_names(schema: Schema) -> set[str]:
    """요청 본문에 쓰이는 컴포넌트 스키마 이름"""
    names = set()
    for op in _operations(schema).values():
        content = op.get("requestBody", {}).get("content", {})
        for media in content.values():
            ref = media.get("schema", {}).get("$ref", "")
            if ref.startswith("#/components/schemas/"):
                names.add(ref.rsplit("/", 1)[-1])
    return names


def _type_of(prop: Schema) -> Any:
    if "$ref" in prop:
        return prop["$ref"]
    if "anyOf" in prop:
        return sorted(json.dumps(p, sort_keys=True) for p in prop["anyOf"])
    return prop.get("type")


def breaking_changes(old: Schema, new: Schema) -> list[str]:
    """old 계약을 쓰는 클라이언트를 깨뜨릴 수 있는 변경 목록"""
    problems: list[str] = []

    old_ops, new_ops = _operations(old), _operations(new)
    for key in sorted(old_ops.keys() - new_ops.keys()):
        problems.append(f"엔드포인트 삭제: {key[0]} {key[1]}")
    for key in sorted(old_ops.keys() & new_ops.keys()):
        old_params = {
            (p.get("in"), p.get("name")) for p in old_ops[key].get("parameters", [])
        }
        for p in new_ops[key].get("parameters", []):
            if p.get("required") and (p.get("in"), p.get("name")) not in old_params:
                problems.append(f"새 필수 파라미터: {key[0]} {key[1]} {p.get('name')}")

    old_schemas = old.get("components", {}).get("schemas", {})
    new_schemas = new.get("components", {}).get("schemas", {})
    request_names = _request_schema_names(new)
    for name, old_s in sorted(old_schemas.items()):
        new_s = new_schemas.get(name)
        if new_s is None:
            problems.append(f"스키마 삭제: {name}")
            continue
        old_props = old_s.get("properties", {})
        new_props = new_s.get("properties", {})
        for prop in sorted(old_props.keys() - new_props.keys()):
            problems.append(f"필드 삭제: {name}.{prop}")
        for prop in sorted(old_props.keys() & new_props.keys()):
            if _type_of(old_props[prop]) != _type_of(new_props[prop]):
                problems.append(f"필드 타입 변경: {name}.{prop}")
            old_enum = set(old_props[prop].get("enum", []))
            new_enum = set(new_props[prop].get("enum", old_enum))
            for value in sorted(old_enum - new_enum, key=str):
                problems.append(f"허용 값 삭제: {name}.{prop} = {value}")
        if name in request_names:
            added_required = set(new_s.get("required", [])) - set(old_s.get("required", []))
            for prop in sorted(added_required):
                problems.append(f"요청에 새 필수 필드: {name}.{prop}")
        old_enum = set(old_s.get("enum", []))
        for value in sorted(old_enum - set(new_s.get("enum", old_enum)), key=str):
            problems.append(f"허용 값 삭제: {name} = {value}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--write", action="store_true", help="지금 API로 계약 파일을 갱신")
    args = parser.parse_args(argv)

    new = current_schema()
    old = load_contract() if CONTRACT_PATH.exists() else None

    if args.write:
        if old is not None:
            for problem in breaking_changes(old, new):
                print(f"주의(호환성 깨짐): {problem}")
        CONTRACT_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONTRACT_PATH.write_text(dump(new), encoding="utf-8")
        print(f"계약 파일을 갱신했습니다: {CONTRACT_PATH.relative_to(ROOT)}")
        return 0

    if old is None:
        print("계약 파일이 없습니다. --write로 먼저 만드세요.")
        return 1
    if dump(old) == dump(new):
        print("OpenAPI 계약과 API가 같습니다.")
        return 0
    print("API가 계약(contracts/openapi.json)과 다릅니다.")
    for problem in breaking_changes(old, new):
        print(f"- 호환성 깨짐: {problem}")
    print("의도한 변경이면 `python scripts/openapi_contract.py --write`로 계약을 갱신하세요.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
