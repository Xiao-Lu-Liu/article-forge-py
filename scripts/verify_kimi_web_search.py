"""Verify if Kimi /anthropic endpoint supports web_search_20250305."""

import os
import sys

try:
    from anthropic import Anthropic
except ImportError:
    print("ERROR: anthropic SDK not installed. Run: pip install anthropic")
    sys.exit(1)


def test_non_streaming():
    """Test basic web_search tool use (non-streaming)."""
    client = Anthropic(
        base_url=os.getenv("ANTHROPIC_BASE_URL", "https://api.moonshot.cn/anthropic"),
        api_key=os.getenv("ANTHROPIC_API_KEY") or os.getenv("MOONSHOT_API_KEY"),
    )

    print("=" * 60)
    print("Test 1: Non-streaming web_search_20250305")
    print("=" * 60)

    try:
        response = client.messages.create(
            model="kimi-k2.6",
            max_tokens=4096,
            tools=[{"type": "web_search_20250305", "name": "web_search"}],
            messages=[
                {"role": "user", "content": "搜索 Voyager Minecraft lifelong learning agent"}
            ],
        )

        print(f"Stop reason: {response.stop_reason}")
        print(f"Content blocks count: {len(response.content)}")
        print("-" * 40)

        for i, block in enumerate(response.content):
            block_type = block.type
            print(f"Block {i}: type={block_type}")
            if block_type == "web_search_tool_result":
                if hasattr(block, "content") and isinstance(block.content, list):
                    for hit in block.content:
                        print(f"  - title={hit.title}, url={hit.url}")
                else:
                    print(f"  - content={getattr(block, 'content', 'N/A')}")
            elif block_type == "text":
                print(f"  - text preview: {block.text[:200]}...")
            elif block_type == "tool_use":
                print(f"  - tool_use: name={block.name}, input={block.input}")
            else:
                print(f"  - raw: {block}")

        return True
    except Exception as exc:
        print(f"FAILED: {exc}")
        return False


def test_streaming():
    """Test streaming web_search tool use."""
    client = Anthropic(
        base_url=os.getenv("ANTHROPIC_BASE_URL", "https://api.moonshot.cn/anthropic"),
        api_key=os.getenv("ANTHROPIC_API_KEY") or os.getenv("MOONSHOT_API_KEY"),
    )

    print()
    print("=" * 60)
    print("Test 2: Streaming web_search_20250305")
    print("=" * 60)

    try:
        with client.messages.stream(
            model="kimi-k2.6",
            max_tokens=4096,
            tools=[{"type": "web_search_20250305", "name": "web_search"}],
            messages=[
                {"role": "user", "content": "搜索 Voyager Minecraft agent"}
            ],
        ) as stream:
            for event in stream:
                print(f"Event type: {event.type}")
                if event.type == "content_block_delta":
                    delta = event.delta
                    print(f"  Delta type: {delta.type}")
                elif event.type == "content_block_start":
                    block = event.content_block
                    print(f"  Block start: type={block.type}")
                elif event.type == "message_stop":
                    print(f"  Stop reason: {event.message.stop_reason}")

        return True
    except Exception as exc:
        print(f"FAILED: {exc}")
        return False


if __name__ == "__main__":
    ok1 = test_non_streaming()
    ok2 = test_streaming()

    print()
    print("=" * 60)
    if ok1 and ok2:
        print("RESULT: Kimi /anthropic endpoint SUPPORTS web_search_20250305")
        print("You can borrow Claude Code's implementation.")
    elif ok1:
        print("RESULT: Non-streaming works, streaming failed (check error above)")
    else:
        print("RESULT: Kimi /anthropic endpoint DOES NOT support web_search_20250305")
        print("Fallback: use Brave API or wait for Kimi official support.")
    print("=" * 60)
