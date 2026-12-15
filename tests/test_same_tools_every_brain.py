"""Every brain gets the same WhatsApp tools: given to one brain raw, the server's send took "me" as a name."""

from happy import tools


def test_no_whatsapp_tool_is_kept_from_any_brain():
    tools.load()
    kept = [t.name for t in tools.REGISTRY.values() if t.name.startswith("whatsapp") and t.local_only]
    assert kept == []


def test_the_request_reaches_tools_run_on_another_task():
    import asyncio

    async def elsewhere():
        return tools.said_lately()

    before = tools.asked.set("send the posters here")
    try:
        heard = asyncio.run(elsewhere())
    finally:
        tools.asked.reset(before)
    assert heard.startswith("send the posters here")
