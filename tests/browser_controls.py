"""Optional control-panel check. Requires Playwright and local Chromium."""

import asyncio
import shutil
import tempfile

from playwright.async_api import async_playwright
from test_gateway import WebSession


async def run():
    with tempfile.TemporaryDirectory() as directory:
        web = WebSession()
        await web.start(directory)
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(executable_path=shutil.which("chromium"))
                page = await browser.new_page(viewport={"width": 390, "height": 844})
                page.set_default_timeout(5000)
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                await page.goto(f"http://127.0.0.1:{web.port}/")
                await page.locator("#open").click()
                await page.get_by_label("Main", exact=True).select_option("advanced")
                await page.get_by_label("Reasoning", exact=True).select_option("assistant")
                await page.get_by_label("Answer mode").select_option("main")
                await page.locator("#apply").click()
                await page.reload()
                await page.locator("#open").click()
                assert await page.get_by_label("Main", exact=True).input_value() == "advanced"
                assert await page.get_by_label("Answer mode").input_value() == "main"
                await page.locator("#close").click()

                async def submit():
                    return await page.evaluate("""async () => {
                        const reply = await fetch('/v1/chat/completions', {
                            method: 'POST', headers: {'Content-Type':'application/json'},
                            body: JSON.stringify({messages:[{role:'user',content:'Hi'}],stream:true})
                        });
                        return reply.text();
                    }""")

                assert "qwen4b" in await submit()
                await page.locator("#open").click()
                await page.locator("#reset").click()
                await page.locator("#apply").click()
                assert "qwen15b" in await submit()
                await page.locator("#open").click()
                await page.get_by_label("Visual designer").select_option("@reference")
                await page.locator("#apply").click()

                # Simulate the native Markdown renderer, then re-create its link on reload.
                url = await page.evaluate("""async () => {
                    const reply=await fetch('/v1/chat/completions',{
                        method:'POST',headers:{'Content-Type':'application/json'},
                        body:JSON.stringify({messages:[{role:'user', content:'/visual rc'}]})
                    });
                    const text=(await reply.json()).choices[0].message.content;
                    return text.match(/\\/you-ai\\/artifacts\\/[0-9a-f]{32}/)[0];
                }""")
                for _ in range(2):
                    await page.evaluate(
                        """url=>{
                        const a=document.createElement('a');
                        a.href=url;
                        a.textContent='Open interactive visual';
                        document.body.append(a);
                    }""",
                        url,
                    )
                    frame = page.frame_locator("iframe")
                    await frame.get_by_role("heading", name="RC transient").wait_for()
                    before = await frame.locator(".lv-info").nth(1).inner_text()
                    await frame.locator("input").first.press("ArrowRight")
                    assert before != await frame.locator(".lv-info").nth(1).inner_text()
                    await page.reload()
                assert not errors, errors
                await browser.close()
        finally:
            await web.close()


if __name__ == "__main__":
    asyncio.run(run())
