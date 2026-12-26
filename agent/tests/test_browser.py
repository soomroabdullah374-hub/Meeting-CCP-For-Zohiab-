from ccp_agent.browser import redact


def test_the_token_never_reaches_the_log():
    token = "eyJhbGciOiJIUzI1NiJ9.eyJhdWQiOiJjY3AifQ.c2ln"
    for text in (f"WebSocket to 'wss://x/xmpp-websocket?room=a&token={token}' failed", f"jwt {token} is bad"):
        assert "eyJ" not in redact(text) and "[hidden]" in redact(text)
