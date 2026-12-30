"""Claude Code SessionStart 훅: 켤 때마다 새 논문 추천을 요청한다."""
import json

REQUEST = """이번 세션의 DBpia 논문 추천을 새로 만든다. 사용자의 첫 메시지에 답할 때 한 번만 진행하라.
사용자가 다른 일을 요청했다면 그 일을 먼저 끝내고, 추천은 답변 끝에 짧게 덧붙인다.
1. dbpia MCP의 get_interests로 관심사를 확인한다. 기록이 비어 있으면 관심 키워드를 물어보고 멈춘다.
2. WebSearch를 allowed_domains=["dbpia.co.kr"]로 2~3회 실행해 비슷한 논문을 찾는다.
   이전에 추천한 논문은 3번에서 빠지므로, 남는 후보가 적으면 검색어를 바꿔 1~2회 더 찾는다.
3. filter_unread로 이미 본 논문을 빼고, 관심사와 무관한 결과도 버린다.
4. 최대 3편을 고르되 가능하면 1편은 인접 분야로 한다. 맞는 논문이 적으면 억지로 채우지 않는다.
5. save_recommendations로 저장하고 제목 링크와 추천 이유 한 줄을 보여준다.
dbpia MCP를 쓸 수 없으면 그 사실만 한 줄로 알린다."""


def build():
    return {
        "systemMessage": "📚 DBpia 논문 추천: 첫 메시지를 보내면 새 목록을 찾아드려요.",
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": REQUEST,
        },
    }


if __name__ == "__main__":
    print(json.dumps(build()))
