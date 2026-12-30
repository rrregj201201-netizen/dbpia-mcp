"""Claude Code SessionStart 훅: 켤 때마다 새 논문 추천을 요청한다."""
import json

# 절차는 MCP 안내문(server.py)에만 둔다. 여기에는 언제 실행할지만 적는다.
REQUEST = """이번 세션의 DBpia 논문 추천을 dbpia MCP 안내문의 순서대로 새로 만든다. 사용자의 첫 메시지에 답할 때 한 번만 진행하라.
사용자가 다른 일을 요청했다면 그 일을 먼저 끝내고, 추천은 답변 끝에 짧게 덧붙인다.
dbpia MCP를 쓸 수 없으면 그 사실만 한 줄로 알린다."""


def build():
    return {
        "systemMessage": "📚 DBpia 논문 추천: 첫 메시지를 보내면 새 목록을 찾아드려요.",
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": REQUEST,
        },
    }


def main():
    print(json.dumps(build()))


if __name__ == "__main__":
    main()
