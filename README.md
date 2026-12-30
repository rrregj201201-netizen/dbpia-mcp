# dbpia-mcp

직접 등록한 관심 키워드와 내 DBpia 방문 기록을 바탕으로, 비슷하지만 아직 읽지 않았을 논문을 Claude Code를 켤 때마다 새로 추천하게 하는 MCP 서버입니다. DBpia API 키가 필요 없습니다.

| 구성 | 역할 |
|---|---|
| `server.py` | MCP 도구: `get_interests`, `update_keywords`, `filter_unread`, `save_recommendations`, `mark_paper` |
| `session_start.py` | Claude Code를 켤 때 추천을 요청하는 훅 |
| `store.py` | 방문 기록 읽기와 저장 |

## 설치

    python -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python -m unittest

## 관심 키워드

방문 기록이 없어도 키워드만 등록하면 추천받을 수 있습니다. Claude에게 말하면 됩니다.

- 등록: "관심 키워드에 토픽모델링 추가해줘"
- 삭제: "관심 키워드에서 토픽모델링 빼줘"

## 개인정보

- Chrome/Edge 기록에서 `dbpia.co.kr` 주소만 읽으며 원본은 수정하지 않습니다.
- 데이터는 `%LOCALAPPDATA%\dbpia-mcp\dbpia.db`에 저장됩니다. 이 폴더를 지우면 초기화됩니다.
- 관심 키워드는 Claude와 웹 검색으로 전송됩니다.

## 토큰 절약

- 추천하고 남은 후보는 14일 동안 저장해 다음 추천에 씁니다. 맞는 후보가 3편 이상이면 웹 검색을 하지 않습니다.
- 후보가 부족할 때만 검색하며, 한 번에 최대 2회입니다.

## 한계

- 다른 기기나 PDF로 읽은 논문은 알 수 없습니다. "이 논문 읽었어"라고 말하면 표시됩니다.
- 웹 검색에 잡히는 논문만 추천할 수 있습니다.
